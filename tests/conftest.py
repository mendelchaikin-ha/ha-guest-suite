import sys
from types import ModuleType

import pytest

# The test helper brings its own, empty custom_components folder. Use this repo's.
_package = ModuleType("custom_components")
_package.__path__ = ["custom_components"]
sys.modules["custom_components"] = _package


@pytest.fixture(autouse=True)
def _custom(enable_custom_integrations):
    return
