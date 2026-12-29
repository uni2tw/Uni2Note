import os

from noteapp import create_app

app = create_app()

if __name__ == '__main__':
    port = int(os.environ.get('PORT', '5000'))
    # The Werkzeug debugger allows running arbitrary code, so it is opt-in and
    # must never be enabled on a server others can reach.
    debug = os.environ.get('FLASK_DEBUG') == '1'
    print('Owner token (browser login): %s' % app.config['OWNER_TOKEN_FILE'])
    print('Agent token (limited API): %s' % app.config['AGENT_TOKEN_FILE'])
    app.run(host='127.0.0.1', port=port, debug=debug)
