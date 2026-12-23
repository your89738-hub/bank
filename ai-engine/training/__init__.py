"""Offline training helpers for the handwriting recognizer (D18/D51).

Nothing in this package is imported by the runtime engine. It prepares labelled line
crops, trains a CTC recognizer on a GPU (for example Colab T4) and evaluates text
metrics. Outputs contain customer text when real forms are used, so they must stay
outside the repository and be deleted after training.
"""

__all__: list[str] = []
