"""Errors that Tools raise and graphs handle.

Tools live outside ``app.graphs`` and must not import it, so the error types the
graphs react to are defined here.
"""


class VisionUnavailable(RuntimeError):
    """The fridge Vision output is still invalid after the Tool's own retry.

    docs/contracts/fridge_vision.md section 4: on a schema failure the Tool (R6)
    calls Vision once more by itself. That retry is not a parent retake and the
    graph never sees it. Only when the retry fails too does the Tool raise this
    error; the graph (R2) then asks the parent for a retake, which counts as one
    retake.
    """


class InvalidVisionResponse(VisionUnavailable):
    """The provider response did not pass the Vision output contract."""


class PlateCleanupNotQueued(RuntimeError):
    """A rejected plate must stay in the checkpoint until cleanup can be queued."""
