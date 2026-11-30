import os
import subprocess
from pathlib import Path

from fastapi.testclient import TestClient

from fogofwar import routes, store
from fogofwar.graph import build_graph
from fogofwar.server import create_app

WEB = '''\
from flask import Flask
from weather.client import fetch_forecast
from weather.parse import daily_highs

app = Flask(__name__)


@app.route("/forecast")
def forecast():
    raw = fetch_forecast("Dubai")
    return {"highs": daily_highs(raw)}


def main():
    print(daily_highs(fetch_forecast("Dubai")))
'''

CLIENT = '''\
import requests


def build_url(city):
    return f"https://api.example.com/forecast?q={city}"


def fetch_forecast(city):
    return requests.get(build_url(city)).json()
'''

PARSE = '''\
def to_celsius(k):
    return k - 273.15


def daily_highs(raw):
    return [round(to_celsius(d["max"]), 1) for d in raw["days"]]


def unused_helper():
    return 0
'''

TEST = '''\
from weather.parse import daily_highs


def test_highs():
    assert daily_highs({"days": [{"max": 300}]}) == [26.9]
'''


def commit(repo: Path, msg: str) -> None:
    env = {**os.environ, "GIT_AUTHOR_NAME": "Ada", "GIT_AUTHOR_EMAIL": "ada@example.com",
           "GIT_COMMITTER_NAME": "Ada", "GIT_COMMITTER_EMAIL": "ada@example.com"}
    subprocess.run(["git", "add", "-A"], cwd=repo, check=True, env=env)
    subprocess.run(["git", "commit", "-q", "-m", msg], cwd=repo, check=True, env=env)


def weather_repo(root: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=root, check=True)
    (root / "weather").mkdir()
    (root / "weather" / "__init__.py").write_text("", encoding="utf-8")
    (root / "weather" / "parse.py").write_text(PARSE, encoding="utf-8")
    commit(root, "parse forecast data")
    (root / "weather" / "client.py").write_text(CLIENT, encoding="utf-8")
    (root / "weather" / "web.py").write_text(WEB, encoding="utf-8")
    (root / "tests").mkdir()
    (root / "tests" / "test_parse.py").write_text(TEST, encoding="utf-8")
    commit(root, "feat: forecast page\n\nCo-Authored-By: Claude <noreply@anthropic.com>")
    store.write_json(store.graph_path(root), build_graph(root))
    return root


def test_entries_paths_and_origin(tmp_path):
    repo = weather_repo(tmp_path)
    g = store.read_json(store.graph_path(repo))
    found = {e["id"]: e for e in routes.entries(g, repo, lambda f: f.get("ai_fraction", 0) > 0.3)}

    web = found["weather/web.py::forecast"]
    assert web["kind"] == "web" and web["label"] == "ROUTE /forecast"
    assert found["weather/web.py::main"]["kind"] == "command"
    assert web["reach"] == 5  # forecast, fetch_forecast, build_url, daily_highs, to_celsius
    # tests are never starting points, and a lone uncalled helper is not one either
    assert not any(i.startswith("tests/") for i in found) and "weather/parse.py::unused_helper" not in found

    tree = [(n["name"], n["depth"]) for n in web["tree"]]
    assert tree == [("forecast", 0), ("fetch_forecast", 1), ("build_url", 2), ("daily_highs", 1), ("to_celsius", 2)]
    assert web["fogged"] == 3  # forecast, fetch_forecast, build_url: the human-written parser is lit

    # both main and the web route reach it in two calls; a command outranks a route
    assert routes.path_to(g, repo, "weather/parse.py::to_celsius") == [
        "weather/web.py::main", "weather/parse.py::daily_highs", "weather/parse.py::to_celsius"]
    # with the web route open, the path follows it instead
    assert routes.path_to(g, repo, "weather/parse.py::to_celsius", prefer="weather/web.py::forecast")[0] == \
        "weather/web.py::forecast"
    # a preferred route that does not reach the function changes nothing
    assert routes.path_to(g, repo, "weather/client.py::build_url", prefer="weather/parse.py::daily_highs")[0] == \
        "weather/web.py::main"
    assert routes.path_to(g, repo, "weather/parse.py::unused_helper") == []

    fn = {f["id"]: f for f in g["functions"]}
    o = routes.origin(fn["weather/client.py::build_url"], g["commits"])
    assert o["summary"] == "feat: forecast page" and o["ai"]
    assert routes.origin(fn["weather/parse.py::to_celsius"], g["commits"])["summary"] == "parse forecast data"


def test_routes_api(tmp_path):
    repo = weather_repo(tmp_path)
    c = TestClient(create_app(repo))
    es = c.get("/api/routes").json()["entries"]
    assert es[0]["kind"] == "command" and "tree" not in es[0]
    tree = c.get("/api/route", params={"id": "weather/web.py::forecast"}).json()["tree"]
    assert tree[0]["id"] == "weather/web.py::forecast" and len(tree) == 5
    t = c.get("/api/tile", params={"id": "weather/client.py::build_url"}).json()
    assert [r["id"] for r in t["route"]][-2:] == ["weather/client.py::fetch_forecast", "weather/client.py::build_url"]
    assert t["origin"]["summary"] == "feat: forecast page"
    assert c.get("/api/route", params={"id": "nope"}).status_code == 404
