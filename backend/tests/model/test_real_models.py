import os

import pytest


@pytest.mark.model
@pytest.mark.skipif(
    os.getenv("RUN_MODEL_TESTS") != "1", reason="Set RUN_MODEL_TESTS=1 after downloading models"
)
def test_model_environment_is_explicit() -> None:
    import paddleocr
    from FlagEmbedding import BGEM3FlagModel

    assert paddleocr.__version__
    assert BGEM3FlagModel
