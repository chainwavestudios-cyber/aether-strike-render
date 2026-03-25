"""
Aether-Strike Render service — standalone from Scrappy.
Exposes POST /storm-intersection (Oracle OpenAddresses + Shapely PIP).
"""

import os

from flask import Flask, jsonify

from storm_intersection import storm_bp


def create_app():
    app = Flask(__name__)
    app.register_blueprint(storm_bp)

    @app.get("/health")
    def health():
        return jsonify({"ok": True, "service": "aether-strike-render"})

    return app


app = create_app()

if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="0.0.0.0", port=port, debug=os.environ.get("FLASK_DEBUG") == "1")
