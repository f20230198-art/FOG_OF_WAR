// Imperative PixiJS renderer for the fog map. React owns data and panels; this
// owns the canvas: tiles, lantern glow, region borders, the fog shader, picking,
// pan/zoom and the reveal animation.

import {
  Application,
  BlurFilter,
  Container,
  Geometry,
  Graphics,
  GraphicsContext,
  Mesh,
  RenderTexture,
  Shader,
} from "pixi.js";
import { fogFragment, fogVertex } from "./fogShader";
import { HEX, NEIGHBOURS, hexCorners, key, pixelToAxial, type Cell, type Layout } from "./hexLayout";

const INK = 0x0e1116;
const AMBER = 0xf2b84b;
const PAPER = 0xe7e2d8;
const FOGGED_BASE = 0x262e3a;
const GRID = 0x1d242e;
const MASK_SCALE = 0.5;
const REVEAL_MS = 800;
const ROLL_IN_MS = 1400;

const rgb = (hex: number) => new Float32Array([((hex >> 16) & 255) / 255, ((hex >> 8) & 255) / 255, (hex & 255) / 255]);

function lerpColor(a: number, b: number, t: number): number {
  const ar = (a >> 16) & 255, ag = (a >> 8) & 255, ab = a & 255;
  const br = (b >> 16) & 255, bg = (b >> 8) & 255, bb = b & 255;
  return (
    (Math.round(ar + (br - ar) * t) << 16) | (Math.round(ag + (bg - ag) * t) << 8) | Math.round(ab + (bb - ab) * t)
  );
}

const easeOutCubic = (t: number) => 1 - Math.pow(1 - t, 3);
const easeInOut = (t: number) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

type Anim = { start: number; dur: number; step: (p: number) => void; done?: () => void };

export type EngineHandlers = {
  onSelect: (id: string | null) => void;
  onHover: (cell: Cell | null, x: number, y: number) => void;
};

export class MapEngine {
  private app = new Application();
  private world = new Container();
  private grid = new Graphics();
  private glowLayer = new Container();
  private tileLayer = new Container();
  private borders = new Container();
  private marks = new Graphics();
  private ring = new Graphics();
  private maskRoot = new Container();
  private maskInner = new Container();
  private maskFog = new Graphics();
  private maskReveal = new Graphics();
  private maskRT: RenderTexture | null = null;
  private fogMesh: Mesh<Geometry, Shader> | null = null;
  private uniforms: Record<string, unknown> | null = null;

  private tileG = new Map<string, Graphics>();
  private glowG = new Map<string, Graphics>();
  private layout: Layout | null = null;
  private fogged = new Set<string>();
  private revealing: string | null = null;
  private arriving = new Map<string, number>(); // tiles fog is rolling over: id -> 0..1
  private selected: string | null = null;
  private highlight = new Set<string>();
  private pendingFocus: [string, number] | null = null;
  private hovered: Cell | null = null;
  private anims: Anim[] = [];
  private ready = false;
  private destroyed = false;
  private cleanup: (() => void)[] = [];
  private host: HTMLElement | null = null;
  private labels: HTMLElement | null = null;
  private handlers: EngineHandlers | null = null;

  async init(host: HTMLElement, labels: HTMLElement, handlers: EngineHandlers): Promise<void> {
    this.host = host;
    this.labels = labels;
    this.handlers = handlers;
    await this.app.init({
      resizeTo: host,
      background: INK,
      antialias: true,
      preference: "webgl",
      autoDensity: true,
      resolution: Math.min(window.devicePixelRatio || 1, 2),
    });
    if (this.destroyed) {
      this.app.destroy(true, { children: true, texture: true });
      return;
    }
    host.appendChild(this.app.canvas);
    this.app.canvas.style.display = "block";

    this.glowLayer.filters = [new BlurFilter({ strength: 12, quality: 3 })];
    this.glowLayer.blendMode = "add";
    this.glowLayer.alpha = 0.5;
    this.world.addChild(this.grid, this.glowLayer, this.tileLayer, this.borders, this.marks, this.ring);
    this.app.stage.addChild(this.world);

    this.maskReveal.blendMode = "add";
    this.maskInner.addChild(this.maskFog, this.maskReveal);
    this.maskInner.filters = [new BlurFilter({ strength: HEX * MASK_SCALE * 1.1, quality: 4 })];
    this.maskRoot.addChild(this.maskInner);

    this.app.ticker.add((tk) => {
      if (this.uniforms) (this.uniforms as { uTime: number }).uTime += tk.deltaMS / 1000;
      const now = performance.now();
      this.anims = this.anims.filter((a) => {
        const p = Math.min(1, (now - a.start) / a.dur);
        a.step(p);
        if (p >= 1) {
          a.done?.();
          return false;
        }
        return true;
      });
    });
    this.bindInput();
    this.ready = true;
    if (this.layout) this.build();
  }

  destroy(): void {
    this.destroyed = true;
    this.cleanup.forEach((f) => f());
    if (this.ready) {
      this.maskRT?.destroy(true);
      this.app.destroy(true, { children: true, texture: true });
    }
  }

  // ------------------------------------------------------------------ data

  setLayout(layout: Layout, fogged: Set<string>): void {
    // A rebuilt map (new functions, e.g. Claude just wrote some) rolls fog over what is newly fogged.
    const before = this.layout ? this.fogged : null;
    this.layout = layout;
    this.fogged = new Set(fogged);
    if (!this.ready) return;
    this.build();
    if (before) this.rollIn([...this.fogged].filter((id) => !before.has(id)));
  }

  setFog(fogged: Set<string>): void {
    if (this.revealing) return;
    const before = this.fogged;
    this.fogged = new Set(fogged);
    if (!this.ready || !this.layout) return;
    const added = [...this.fogged].filter((id) => !before.has(id));
    for (const c of this.layout.cells) {
      if (!added.includes(c.tile.id) && !this.arriving.has(c.tile.id)) this.paintTile(c, this.fogged.has(c.tile.id) ? 0 : 1);
    }
    this.renderMask();
    this.rollIn(added);
  }

  /** Fog drifts in over tiles that just became fogged (1.4 s): the tile dims as the cloud thickens. */
  private rollIn(ids: string[]): void {
    const cells = ids.map((id) => this.layout?.byId.get(id)).filter((c): c is Cell => !!c);
    if (!cells.length) return;
    for (const c of cells) this.arriving.set(c.tile.id, 0);
    this.renderMask();
    this.anims.push({
      start: performance.now(),
      dur: ROLL_IN_MS,
      step: (p) => {
        const e = easeInOut(p);
        for (const c of cells) {
          this.arriving.set(c.tile.id, e);
          this.paintTile(c, 1 - e);
        }
        this.renderMask();
      },
      done: () => {
        for (const c of cells) this.arriving.delete(c.tile.id);
        this.renderMask();
      },
    });
  }

  setSelected(id: string | null): void {
    this.selected = id;
    this.drawMarks();
  }

  /** Outline a set of tiles, e.g. everything one commit touched. */
  setHighlight(ids: Set<string>): void {
    this.highlight = ids;
    this.drawMarks();
  }

  /** Pan so the tile sits in the middle of the visible area (left of `insetRight` px). */
  focus(id: string, insetRight = 0): void {
    const c = this.layout?.byId.get(id);
    if (!c || !this.ready || !this.tileG.size) {
      this.pendingFocus = [id, insetRight];
      return;
    }
    const s = this.world.scale.x;
    const vw = this.app.screen.width - insetRight;
    const tx = vw / 2 - c.x * s;
    const ty = this.app.screen.height / 2 - c.y * s;
    const fx = this.world.x;
    const fy = this.world.y;
    const sx = c.x * s + fx;
    const sy = c.y * s + fy;
    if (sx > 60 && sx < vw - 60 && sy > 60 && sy < this.app.screen.height - 60) return;
    this.anims.push({
      start: performance.now(),
      dur: 450,
      step: (p) => {
        const e = easeInOut(p);
        this.world.position.set(fx + (tx - fx) * e, fy + (ty - fy) * e);
        this.syncLabels();
      },
    });
  }

  /** Fog dissolves outward from the tile (0.8 s) and the lantern light warms up. */
  reveal(id: string): Promise<void> {
    const c = this.layout?.byId.get(id);
    if (!c || !this.ready || !this.uniforms || !this.layout) return Promise.resolve();
    if (this.revealing === id || !this.fogged.has(id)) return Promise.resolve(); // already lifting or lit
    this.revealing = id;
    this.renderMask();
    const b = this.layout.bounds;
    const rv = (this.uniforms as { uReveal: Float32Array }).uReveal;
    rv[0] = c.x - b.x;
    rv[1] = c.y - b.y;
    rv[3] = HEX * 1.9;
    return new Promise((resolve) => {
      this.anims.push({
        start: performance.now(),
        dur: REVEAL_MS,
        step: (p) => {
          const e = easeOutCubic(p);
          rv[2] = Math.max(0.0001, e);
          this.paintTile(c, e);
          this.ring.clear();
          this.ring
            .circle(c.x, c.y, HEX * (0.9 + 2.6 * e))
            .stroke({ width: 1 + 2 * (1 - e), color: AMBER, alpha: 0.55 * (1 - e) });
        },
        done: () => {
          this.fogged.delete(id);
          this.revealing = null;
          rv[2] = 0;
          this.ring.clear();
          this.renderMask();
          resolve();
        },
      });
    });
  }

  fit(insetRight = 0): void {
    if (!this.layout || !this.ready) return;
    const b = this.layout.bounds;
    const vw = Math.max(200, this.app.screen.width - insetRight);
    const vh = this.app.screen.height;
    const s = Math.min(vw / b.w, vh / b.h) * 0.94;
    this.world.scale.set(s);
    this.world.position.set(vw / 2 - (b.x + b.w / 2) * s, vh / 2 - (b.y + b.h / 2) * s);
    this.syncLabels();
  }

  // ------------------------------------------------------------------ drawing

  private build(): void {
    const layout = this.layout!;
    this.tileLayer.removeChildren().forEach((c) => c.destroy());
    this.glowLayer.removeChildren().forEach((c) => c.destroy());
    this.borders.removeChildren().forEach((c) => c.destroy());
    this.tileG.clear();
    this.glowG.clear();

    this.drawGrid(layout);
    const tileCtx = new GraphicsContext().poly(hexCorners(0, 0, HEX * 0.9)).fill(0xffffff);
    const glowCtx = new GraphicsContext().poly(hexCorners(0, 0, HEX * 1.05)).fill(AMBER);
    for (const c of layout.cells) {
      const g = new Graphics(tileCtx);
      g.position.set(c.x, c.y);
      this.tileLayer.addChild(g);
      this.tileG.set(c.tile.id, g);
      const gl = new Graphics(glowCtx);
      gl.position.set(c.x, c.y);
      this.glowLayer.addChild(gl);
      this.glowG.set(c.tile.id, gl);
      this.paintTile(c, this.fogged.has(c.tile.id) ? 0 : 1);
    }
    this.drawBorders(layout);
    this.buildFog(layout);
    this.drawMarks();
    this.fit();
    if (this.pendingFocus) {
      const [id, inset] = this.pendingFocus;
      this.pendingFocus = null;
      this.focus(id, inset);
    }
  }

  /** light: 0 = under fog, 1 = lit. Brightness follows how much of the tile a human wrote. */
  private paintTile(c: Cell, light: number): void {
    const g = this.tileG.get(c.tile.id);
    const gl = this.glowG.get(c.tile.id);
    if (!g || !gl) return;
    const t = c.tile;
    const cleared = t.understood || t.ai_fraction > 0.3;
    const litAlpha = cleared ? 0.9 : 0.72 - t.ai_fraction * 0.6;
    g.tint = lerpColor(FOGGED_BASE, AMBER, light);
    g.alpha = 1 + (litAlpha - 1) * light;
    gl.alpha = light * (cleared ? 1 : 0.55 + (0.3 - t.ai_fraction));
  }

  private drawGrid(layout: Layout): void {
    const b = layout.bounds;
    const margin = HEX * 10;
    const x0 = b.x - margin;
    const x1 = b.x + b.w + margin;
    const r0 = Math.floor((b.y - margin) / (HEX * 1.5));
    const r1 = Math.ceil((b.y + b.h + margin) / (HEX * 1.5));
    const step = HEX * Math.sqrt(3);
    const cx = b.x + b.w / 2;
    const cy = b.y + b.h / 2;
    const reach = Math.max(b.w, b.h) / 2 + margin;
    this.grid.clear();
    for (let r = r0; r <= r1; r++) {
      for (let q = Math.floor(x0 / step - r / 2); q <= Math.ceil(x1 / step - r / 2); q++) {
        if (layout.byKey.has(key(q, r))) continue;
        const x = HEX * Math.sqrt(3) * (q + r / 2);
        const y = HEX * 1.5 * r;
        if (x < b.x - margin || x > b.x + b.w + margin || y < b.y - margin || y > b.y + b.h + margin) continue;
        const d = Math.hypot(x - cx, y - cy) / reach;
        const alpha = 0.85 * Math.max(0, 1 - d * d);
        if (alpha < 0.04) continue;
        this.grid.poly(hexCorners(x, y, HEX * 0.96)).stroke({ width: 1, color: GRID, alpha });
      }
    }
  }

  private drawBorders(layout: Layout): void {
    const coast = new Graphics();
    const region = new Graphics();
    const file = new Graphics();
    for (const c of layout.cells) {
      const pts = hexCorners(c.x, c.y, HEX);
      NEIGHBOURS.forEach(([dq, dr], i) => {
        const nb = layout.byKey.get(key(c.q + dq, c.r + dr));
        const j = (i + 1) % 6;
        let g: Graphics | null = null;
        if (!nb) g = coast;
        else if (nb.region !== c.region) g = c.tile.id < nb.tile.id ? region : null;
        else if (nb.tile.file !== c.tile.file) g = c.tile.id < nb.tile.id ? file : null;
        if (g) g.moveTo(pts[i * 2], pts[i * 2 + 1]).lineTo(pts[j * 2], pts[j * 2 + 1]);
      });
    }
    coast.stroke({ width: 1.2, color: PAPER, alpha: 0.2 });
    region.stroke({ width: 1.4, color: PAPER, alpha: 0.38 });
    file.stroke({ width: 1, color: PAPER, alpha: 0.09 });
    this.borders.addChild(file, region, coast);
  }

  private buildFog(layout: Layout): void {
    const b = layout.bounds;
    this.maskRT?.destroy(true);
    this.fogMesh?.destroy();
    const w = Math.min(4096, Math.ceil(b.w * MASK_SCALE));
    const h = Math.min(4096, Math.ceil(b.h * MASK_SCALE));
    this.maskRT = RenderTexture.create({ width: w, height: h, resolution: 1 });
    const sx = w / b.w;
    const sy = h / b.h;
    this.maskInner.scale.set(sx, sy);
    this.maskInner.position.set(-b.x * sx, -b.y * sy);

    const geometry = new Geometry({
      attributes: {
        aPosition: [b.x, b.y, b.x + b.w, b.y, b.x + b.w, b.y + b.h, b.x, b.y + b.h],
        aUV: [0, 0, 1, 0, 1, 1, 0, 1],
      },
      indexBuffer: [0, 1, 2, 0, 2, 3],
    });
    const shader = Shader.from({
      gl: { vertex: fogVertex, fragment: fogFragment, name: "fog-of-war" },
      resources: {
        uMask: this.maskRT.source,
        fogUniforms: {
          uTime: { value: 0, type: "f32" },
          uSize: { value: new Float32Array([b.w, b.h]), type: "vec2<f32>" },
          uReveal: { value: new Float32Array([0, 0, 0, 1]), type: "vec4<f32>" },
          uFogColor: { value: rgb(0x8a97a8), type: "vec3<f32>" },
          uAmber: { value: rgb(AMBER), type: "vec3<f32>" },
        },
      },
    });
    this.uniforms = shader.resources.fogUniforms.uniforms;
    this.fogMesh = new Mesh({ geometry, shader });
    this.world.addChildAt(this.fogMesh, this.world.getChildIndex(this.marks));
    this.renderMask();
  }

  private renderMask(): void {
    if (!this.layout || !this.maskRT) return;
    this.maskFog.clear();
    this.maskReveal.clear();
    for (const c of this.layout.cells) {
      const id = c.tile.id;
      if (!this.fogged.has(id)) continue;
      // thicker fog where more of the tile is AI-written
      const density =
        (0.78 + 0.22 * Math.min(1, Math.max(0, (c.tile.ai_fraction - 0.3) / 0.7))) * (this.arriving.get(id) ?? 1);
      const g = id === this.revealing ? this.maskReveal : this.maskFog;
      g.poly(hexCorners(c.x, c.y, HEX * 1.3)).fill({ color: id === this.revealing ? 0x00ff00 : 0xff0000, alpha: density });
    }
    this.app.renderer.render({ container: this.maskRoot, target: this.maskRT, clear: true, clearColor: [0, 0, 0, 0] });
  }

  private drawMarks(): void {
    this.marks.clear();
    if (!this.layout) return;
    for (const id of this.highlight) {
      const c = this.layout.byId.get(id);
      if (c) this.marks.poly(hexCorners(c.x, c.y, HEX * 0.8)).stroke({ width: 1.4, color: PAPER, alpha: 0.85 });
    }
    const h = this.hovered;
    if (h && h.tile.id !== this.selected) {
      this.marks.poly(hexCorners(h.x, h.y, HEX * 0.92)).stroke({ width: 1.25, color: PAPER, alpha: 0.6 });
    }
    const s = this.selected ? this.layout.byId.get(this.selected) : null;
    if (s) {
      this.marks.poly(hexCorners(s.x, s.y, HEX * 0.98)).stroke({ width: 2.2, color: AMBER, alpha: 1 });
    }
  }

  private syncLabels(): void {
    if (!this.labels) return;
    const s = this.world.scale.x;
    this.labels.style.transform = `translate(${this.world.x}px, ${this.world.y}px) scale(${s})`;
    this.labels.dataset.zoom = s > 1.5 ? "near" : "far";
  }

  // ------------------------------------------------------------------ input

  private cellAt(clientX: number, clientY: number): Cell | null {
    if (!this.layout || !this.host) return null;
    const rect = this.host.getBoundingClientRect();
    const s = this.world.scale.x;
    const x = (clientX - rect.left - this.world.x) / s;
    const y = (clientY - rect.top - this.world.y) / s;
    const [q, r] = pixelToAxial(x, y);
    return this.layout.byKey.get(key(q, r)) ?? null;
  }

  private bindInput(): void {
    const el = this.app.canvas;
    let down: { x: number; y: number; wx: number; wy: number; moved: boolean } | null = null;

    const onDown = (e: PointerEvent) => {
      down = { x: e.clientX, y: e.clientY, wx: this.world.x, wy: this.world.y, moved: false };
      el.setPointerCapture(e.pointerId);
    };
    const onMove = (e: PointerEvent) => {
      if (down) {
        const dx = e.clientX - down.x;
        const dy = e.clientY - down.y;
        if (!down.moved && Math.hypot(dx, dy) > 4) down.moved = true;
        if (down.moved) {
          this.world.position.set(down.wx + dx, down.wy + dy);
          this.syncLabels();
          el.style.cursor = "grabbing";
        }
        return;
      }
      const c = this.cellAt(e.clientX, e.clientY);
      if (c !== this.hovered) {
        this.hovered = c;
        this.drawMarks();
        el.style.cursor = c ? "pointer" : "default";
      }
      this.handlers?.onHover(c, e.clientX, e.clientY);
    };
    const onUp = (e: PointerEvent) => {
      if (down && !down.moved) {
        const c = this.cellAt(e.clientX, e.clientY);
        this.handlers?.onSelect(c ? c.tile.id : null);
      }
      down = null;
      el.style.cursor = this.hovered ? "pointer" : "default";
    };
    const onLeave = () => {
      this.hovered = null;
      this.drawMarks();
      this.handlers?.onHover(null, 0, 0);
    };
    const onWheel = (e: WheelEvent) => {
      e.preventDefault();
      const rect = el.getBoundingClientRect();
      const mx = e.clientX - rect.left;
      const my = e.clientY - rect.top;
      const s0 = this.world.scale.x;
      const s1 = Math.min(6, Math.max(0.15, s0 * Math.exp(-e.deltaY * 0.0015)));
      const wx = (mx - this.world.x) / s0;
      const wy = (my - this.world.y) / s0;
      this.world.scale.set(s1);
      this.world.position.set(mx - wx * s1, my - wy * s1);
      this.syncLabels();
    };

    el.addEventListener("pointerdown", onDown);
    el.addEventListener("pointermove", onMove);
    el.addEventListener("pointerup", onUp);
    el.addEventListener("pointerleave", onLeave);
    el.addEventListener("wheel", onWheel, { passive: false });
    this.cleanup.push(() => {
      el.removeEventListener("pointerdown", onDown);
      el.removeEventListener("pointermove", onMove);
      el.removeEventListener("pointerup", onUp);
      el.removeEventListener("pointerleave", onLeave);
      el.removeEventListener("wheel", onWheel);
    });
  }
}
