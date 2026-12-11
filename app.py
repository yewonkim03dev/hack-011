"""CycleRoute AI - Flask application.

Run:  python app.py    (defaults to http://127.0.0.1:5055)
"""

from __future__ import annotations

import os
from datetime import datetime, timezone

from flask import Flask, jsonify, render_template, request

from cycleroute import __version__
from cycleroute.config import LOGISTICS, MATERIALS, SAMPLE_DIR
from cycleroute.optimizer import Scenario
from cycleroute.samples import ensure_samples
from cycleroute import store
from cycleroute.vision import AnalysisError, analyse

MAX_UPLOAD_MB = 12


def create_app() -> Flask:
    app = Flask(__name__, static_folder="cycleroute/static", template_folder="cycleroute/templates")
    app.config["MAX_CONTENT_LENGTH"] = MAX_UPLOAD_MB * 1024 * 1024
    app.json.sort_keys = False

    samples = ensure_samples()
    sample_index = {s["id"]: s for s in samples}
    store.init_db()
    scenario = Scenario()

    # ------------------------------------------------------------------ UI
    @app.get("/")
    def index():
        return render_template(
            "index.html",
            version=__version__,
            materials=MATERIALS,
            logistics=LOGISTICS,
            samples=[{k: v for k, v in s.items() if k != "file"} for s in samples],
            thresholds={"fill": LOGISTICS["fill_trigger_pct"],
                        "critical": LOGISTICS["critical_fill_pct"]},
        )

    # ------------------------------------------------------------------ API
    @app.get("/api/health")
    def health():
        return jsonify({
            "ok": True,
            "version": __version__,
            "samples": len(samples),
            "bins": len(scenario.bins),
            "engine": {"vision": "opencv+numpy", "routing": "networkx held-karp"},
        })

    @app.get("/api/samples")
    def api_samples():
        return jsonify({"samples": [{k: v for k, v in s.items() if k != "file"} for s in samples]})

    @app.get("/api/samples/<path:name>")
    def api_sample_image(name: str):
        safe = os.path.basename(name)
        path = os.path.join(SAMPLE_DIR, safe)
        if not os.path.exists(path):
            return jsonify({"error": "sample not found"}), 404
        with open(path, "rb") as fh:
            data = fh.read()
        resp = app.response_class(data, mimetype="image/png")
        resp.headers["Cache-Control"] = "public, max-age=3600"
        return resp

    @app.post("/api/analyze")
    def api_analyze():
        """Analyse an uploaded image or a bundled sample.

        multipart/form-data: image=<file> [weight_kg=0.03]
        application/json:    {"sample": "pet_bottle_labeled", "weight_kg": 0.03}
        """
        source = "upload"
        filename = None
        payload = None
        weight = None

        def _num(value):
            try:
                return float(value) if value not in (None, "") else None
            except (TypeError, ValueError):
                return None

        if request.files.get("image"):
            f = request.files["image"]
            if not f.filename:
                return jsonify({"error": "empty upload"}), 400
            payload = f.read()
            filename = f.filename
            weight = _num(request.form.get("weight_kg"))
        else:
            body = request.get_json(silent=True) or {}
            sid = body.get("sample") or body.get("sample_id")
            if sid:
                meta = sample_index.get(str(sid))
                if not meta:
                    return jsonify({"error": f"unknown sample '{sid}'"}), 404
                with open(meta["file"], "rb") as fh:
                    payload = fh.read()
                source = "sample"
                filename = f"{sid}.png"
                weight = _num(body.get("weight_kg"))
            elif body.get("image_b64"):
                import base64
                try:
                    payload = base64.b64decode(body["image_b64"].split(",")[-1])
                except Exception:
                    return jsonify({"error": "image_b64 is not valid base64"}), 400
            else:
                return jsonify({"error": "provide an image file, image_b64 or sample id"}), 400

        if not payload:
            return jsonify({"error": "empty payload"}), 400

        try:
            result = analyse(payload, weight_kg=weight if weight and weight > 0 else None)
        except AnalysisError as exc:
            return jsonify({"error": str(exc)}), 422
        except Exception as exc:  # pragma: no cover - defensive
            app.logger.exception("analysis failed")
            return jsonify({"error": f"analysis failed: {exc}"}), 500

        data = result.to_dict()
        data["id"] = store.save_analysis(data, source=source, filename=filename)
        data["source"] = source
        data["filename"] = filename
        data["created_at"] = datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")
        return jsonify(data), 201

    @app.get("/api/history")
    def api_history():
        limit = request.args.get("limit", 20)
        try:
            limit = int(limit)
        except ValueError:
            return jsonify({"error": "limit must be an integer"}), 400
        return jsonify({"items": store.list_analyses(limit), "summary": store.summary()})

    @app.get("/api/network")
    def api_network():
        thr = request.args.get("threshold", LOGISTICS["fill_trigger_pct"])
        try:
            thr = float(thr)
        except ValueError:
            return jsonify({"error": "threshold must be a number"}), 400
        if not 0 <= thr <= 100:
            return jsonify({"error": "threshold must be between 0 and 100"}), 400
        return jsonify(scenario.optimise(fill_threshold=thr))

    @app.post("/api/network/tick")
    def api_tick():
        thr = (request.get_json(silent=True) or {}).get("threshold", LOGISTICS["fill_trigger_pct"])
        scenario.sensor_tick()
        return jsonify(scenario.optimise(fill_threshold=float(thr)))

    @app.post("/api/network/reset")
    def api_reset():
        nonlocal scenario
        scenario = Scenario()
        return jsonify(scenario.optimise())

    @app.errorhandler(413)
    def too_large(_):
        return jsonify({"error": f"image larger than {MAX_UPLOAD_MB} MB"}), 413

    @app.errorhandler(404)
    def not_found(_):
        if request.path.startswith("/api/"):
            return jsonify({"error": "not found"}), 404
        return render_template("index.html", version=__version__, materials=MATERIALS,
                               logistics=LOGISTICS,
                               samples=[{k: v for k, v in s.items() if k != "file"} for s in samples],
                               thresholds={"fill": LOGISTICS["fill_trigger_pct"],
                                           "critical": LOGISTICS["critical_fill_pct"]}), 404

    return app


app = create_app()


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5055))
    app.run(host="127.0.0.1", port=port, debug=False)
