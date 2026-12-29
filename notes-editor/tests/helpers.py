import os
import shutil
import tempfile


def make_client(testcase):
    """A test client with the owner token (full access), using throwaway token files."""
    token_dir = tempfile.mkdtemp()
    testcase.addCleanup(shutil.rmtree, token_dir, ignore_errors=True)
    for name in ('owner', 'agent'):
        variable = name.upper() + '_TOKEN_FILE'
        os.environ[variable] = os.path.join(token_dir, name + '.token')
        testcase.addCleanup(os.environ.pop, variable, None)

    from noteapp import create_app
    app = create_app()
    client = app.test_client()
    client.environ_base['HTTP_AUTHORIZATION'] = 'Bearer ' + app.config['OWNER_TOKEN']
    return app, client
