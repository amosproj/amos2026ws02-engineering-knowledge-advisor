from fastembed import TextEmbedding
from fastembed.common.model_description import ModelSource, PoolingType

from config.embedding import EMBEDDING_DIMENSIONS, EMBEDDING_MODEL

MODEL_FILE: str = "onnx/model.onnx"


def create_text_embedding(lazy_load: bool = False) -> TextEmbedding:
    """The fastembed model of ``EMBEDDING_MODEL``, registered as a custom ONNX model when fastembed does not know it.

    Imports nothing of the project but ``config.embedding``, so the image build can run this file alone to download the model.

    Args:
        lazy_load: downloads the model without loading it.
    """
    if not any(
        model["model"].lower() == EMBEDDING_MODEL.lower()
        for model in TextEmbedding.list_supported_models()
    ):
        TextEmbedding.add_custom_model(
            model=EMBEDDING_MODEL,
            pooling=PoolingType.MEAN,
            normalization=True,
            sources=ModelSource(hf=EMBEDDING_MODEL),
            dim=EMBEDDING_DIMENSIONS,
            model_file=MODEL_FILE,
        )
    return TextEmbedding(model_name=EMBEDDING_MODEL, lazy_load=lazy_load)


if __name__ == "__main__":
    create_text_embedding(lazy_load=True)
