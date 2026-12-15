import pytest
from pydantic import ValidationError

from config import Settings


def test_settings_reject_both_ensemble_weights_at_zero():
    with pytest.raises(ValidationError, match="must be greater than 0"):
        Settings(index_name="test-index", vector_weight=0, bm25_weight=0)


def test_settings_accept_one_ensemble_weight_at_zero():
    settings = Settings(index_name="test-index", vector_weight=0, bm25_weight=1)
    assert (settings.vector_weight, settings.bm25_weight) == (0, 1)
