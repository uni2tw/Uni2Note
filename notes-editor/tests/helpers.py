import os
import shutil
import tempfile


def make_client(testcase):
    """A test client that authenticates like an agent, with a throwaway token file."""
    token_dir = tempfile.mkdtemp()
    testcase.addCleanup(shutil.rmtree, token_dir, ignore_errors=True)
    os.environ['AGENT_TOKEN_FILE'] = os.path.join(token_dir, 'agent.token')
    testcase.addCleanup(os.environ.pop, 'AGENT_TOKEN_FILE', None)

    from noteapp import create_app
    app = create_app()
    client = app.test_client()
    client.environ_base['HTTP_AUTHORIZATION'] = 'Bearer ' + app.config['AGENT_TOKEN']
    return app, client
