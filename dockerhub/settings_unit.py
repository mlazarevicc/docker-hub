import os

os.environ['UKS_TEST_DB'] = 'ON'

from .settings import *  # noqa: F403,E402
