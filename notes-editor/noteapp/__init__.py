import os

from flask import Flask, render_template, send_file

from .auth import default_token_path, init_auth
from .config import get_notes_root
from .routes import api_bp


def create_app():
    base_dir = os.path.dirname(os.path.abspath(__file__))
    project_dir = os.path.dirname(base_dir)

    app = Flask(
        __name__,
        static_folder=os.path.join(project_dir, 'static'),
        template_folder=os.path.join(project_dir, 'templates'),
    )
    app.config['NOTES_ROOT'] = get_notes_root()
    app.config['OWNER_TOKEN_FILE'] = default_token_path('owner')
    app.config['AGENT_TOKEN_FILE'] = default_token_path('agent')
    init_auth(app)
    app.register_blueprint(api_bp)

    @app.route('/')
    def index():
        return render_template('index.html')

    # Public on purpose so agent tools can import it before they have a token;
    # it only describes the API and holds no note data.
    @app.route('/openapi.json')
    def openapi_spec():
        return send_file(os.path.join(project_dir, 'openapi.json'), mimetype='application/json')

    return app
