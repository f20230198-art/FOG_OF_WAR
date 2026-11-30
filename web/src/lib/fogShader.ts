// GLSL for the fog layer: a quad over the map whose density comes from a
// blurred mask texture (R = fogged tiles, G = the tile currently being
// revealed), animated with two layers of drifting fbm noise.

export const fogVertex = /* glsl */ `#version 300 es
in vec2 aPosition;
in vec2 aUV;
out vec2 vUV;

uniform mat3 uProjectionMatrix;
uniform mat3 uWorldTransformMatrix;
uniform mat3 uTransformMatrix;

void main() {
  mat3 mvp = uProjectionMatrix * uWorldTransformMatrix * uTransformMatrix;
  gl_Position = vec4((mvp * vec3(aPosition, 1.0)).xy, 0.0, 1.0);
  vUV = aUV;
}
`;

export const fogFragment = /* glsl */ `#version 300 es
precision highp float;

in vec2 vUV;
out vec4 finalColor;

uniform sampler2D uMask;
uniform float uTime;
uniform vec2 uSize;      // map size in world units
uniform vec4 uReveal;    // centre x, centre y (world, relative to map origin), progress 0..1, radius
uniform vec3 uFogColor;  // #8A97A8
uniform vec3 uAmber;     // #F2B84B

float hash(vec2 p) {
  p = fract(p * vec2(123.34, 456.21));
  p += dot(p, p + 45.32);
  return fract(p.x * p.y);
}

float noise(vec2 p) {
  vec2 i = floor(p);
  vec2 f = fract(p);
  vec2 u = f * f * (3.0 - 2.0 * f);
  return mix(mix(hash(i), hash(i + vec2(1.0, 0.0)), u.x),
             mix(hash(i + vec2(0.0, 1.0)), hash(i + vec2(1.0, 1.0)), u.x), u.y);
}

float fbm(vec2 p) {
  float v = 0.0;
  float a = 0.5;
  mat2 m = mat2(1.6, 1.2, -1.2, 1.6);
  for (int i = 0; i < 5; i++) {
    v += a * noise(p);
    p = m * p;
    a *= 0.5;
  }
  return v;
}

void main() {
  vec4 m = texture(uMask, vUV);
  float base = m.r;
  float rev = m.g;
  if (base + rev < 0.004) {
    finalColor = vec4(0.0);
    return;
  }

  vec2 world = vUV * uSize;

  // Reveal: the tile's fog dissolves in a ragged ring moving outward.
  float rim = 0.0;
  if (uReveal.z > 0.0 && rev > 0.001) {
    float d = length(world - uReveal.xy) / uReveal.w;
    float edge = (fbm(world * 0.09 + 7.0) - 0.5) * 0.45;
    float front = uReveal.z * 1.45;
    float keep = smoothstep(front - 0.18, front + 0.04, d + edge);
    rim = (1.0 - abs(keep * 2.0 - 1.0)) * (1.0 - uReveal.z) * rev;
    rev *= keep;
  }
  float density = clamp(base + rev, 0.0, 1.0);

  // Ambient drift: slow, always on.
  vec2 p = world * 0.011;
  float t = uTime * 0.045;
  float n1 = fbm(p + vec2(t, t * 0.35));
  float n2 = fbm(p * 2.3 - vec2(t * 0.7, -t * 0.5) + n1 * 1.3);
  float cloud = smoothstep(0.2, 0.85, n1 * 0.55 + n2 * 0.55);

  // Ragged, breathing edges instead of hex-shaped blur.
  float body = smoothstep(0.08, 0.55, density + (n2 - 0.5) * 0.4);
  float alpha = body * mix(0.40, 0.70, cloud);

  vec3 col = uFogColor * mix(0.72, 1.06, n2);
  col = mix(col, uAmber, clamp(rim * 1.6, 0.0, 1.0));
  alpha = max(alpha, rim * 0.85);

  finalColor = vec4(col * alpha, alpha);
}
`;
