"""Flask app: JSON API + the single-page trade viewer."""
import math
import threading
import traceback

from flask import Flask, jsonify, render_template, request
from flask.json.provider import DefaultJSONProvider

from . import config, costs, data, db
from .service import Service


def _clean(o):
    """NaN and infinity are not valid JSON (browsers refuse them): send null instead."""
    if isinstance(o, float):
        return o if math.isfinite(o) else None
    if isinstance(o, dict):
        return {k: _clean(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean(v) for v in o]
    return o


class StrictJSON(DefaultJSONProvider):
    def dumps(self, obj, **kwargs):
        kwargs.setdefault("allow_nan", False)
        return super().dumps(_clean(obj), **kwargs)


def create_app(dsn=None):
    app = Flask(__name__)
    app.json = StrictJSON(app)
    svc = Service(dsn)
    app.config["SVC"] = svc
    job = {"running": False, "done": 0, "total": 0, "current": "", "errors": [], "finished": None, "message": ""}
    job_lock = threading.Lock()

    @app.errorhandler(ValueError)
    def bad_request(e):
        return jsonify(error=str(e)), 400

    @app.errorhandler(KeyError)
    def not_found(e):
        return jsonify(error=str(e.args[0]) if e.args else "not found"), 404

    @app.errorhandler(Exception)
    def server_error(e):
        app.logger.error(traceback.format_exc())
        return jsonify(error=f"Something went wrong on the server: {e}"), 500

    @app.get("/")
    def index():
        return render_template("index.html")

    @app.get("/api/meta")
    def meta():
        m = svc.meta()
        m["costs"] = costs.COSTS
        m["spec"] = {k: {"default": v[0], "kind": v[1], "min": v[2], "max": v[3], "choices": v[4]}
                     for k, v in config.SPEC.items()}
        return jsonify(m)

    @app.post("/api/run")
    def run():
        body = request.get_json(silent=True) or {}
        res = svc.run_backtest(body.get("params", body), force=bool(body.get("force")))
        return jsonify(res)

    @app.post("/api/compare")
    def compare():
        body = request.get_json(silent=True) or {}
        params = body.get("params", body)
        if body.get("mode") == "stop":
            return jsonify(rows=svc.compare_stops(params))
        if body.get("mode") == "sell":
            return jsonify(rows=svc.compare_sells(params))
        return jsonify(rows=svc.compare(params))

    @app.get("/api/chart/<int:run_id>/<int:trade_id>")
    def chart(run_id, trade_id):
        return jsonify(svc.chart(run_id, trade_id))

    @app.post("/api/update")
    def update():
        with job_lock:
            if job["running"]:
                return jsonify(error="An update is already running."), 409
            job.update(running=True, done=0, total=0, current="", errors=[], finished=None, message="Starting")

        def work():
            try:
                with db.conn_ctx(svc.dsn) as conn:
                    def prog(i, n, s):
                        job.update(done=i, total=n, current=s)
                    res = data.update_all(conn, progress=prog)
                job["errors"] = [{"symbol": r["symbol"], "error": r["error"]} for r in res if r["status"] == "error"]
                job["message"] = f"Updated {sum(1 for r in res if r['status'] == 'ok')} of {len(res)} symbols"
            except Exception as e:
                job["message"] = f"Update failed: {e}"
            finally:
                import datetime as dt
                job["running"] = False
                job["finished"] = dt.datetime.now().isoformat(timespec="seconds")

        threading.Thread(target=work, daemon=True).start()
        return jsonify(started=True)

    @app.get("/api/update/status")
    def update_status():
        return jsonify(dict(job))

    return app
