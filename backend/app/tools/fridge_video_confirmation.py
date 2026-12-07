"""Preview the existing parent confirmation flow using local video observations."""

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from app.graphs.fridge_check import FridgeCheckState, add_fridge_check_nodes, to_r3_presence
from app.graphs.runner import GraphRunner, InMemoryJobLedger
from app.graphs.state import CommonState


class PreviewState(CommonState, FridgeCheckState, total=False):
    pass


class _PreviewTools:
    def check_photo_quality(self, image_id: str) -> dict:
        raise RuntimeError("Video confirmation preview does not request photos")

    def recognize_ingredients(self, image_id: str, required: list[dict]) -> dict:
        raise RuntimeError("Video confirmation preview uses the existing video observations")


def _handoff(state: PreviewState) -> dict:
    outcome = to_r3_presence(state)
    all_present = all(
        outcome["presence"].get(item["ingredient_id"]) is True
        for item in state["required_ingredients"]
    )
    return {
        "result": {
            "status": "held",
            "reason": "local_preview",
            **outcome,
            "suggested_next_stage": "A8" if all_present else "A7",
        }
    }


def preview_video_confirmation(
    required: list[dict[str, str]],
    observations: dict,
    parent_answer: dict | None = None,
) -> dict:
    """Ask about every target, including those observed earlier in the video."""
    builder = StateGraph(PreviewState)
    add_fridge_check_nodes(builder, _PreviewTools(), exit_to="handoff")
    builder.add_node("handoff", _handoff)
    builder.add_edge(START, "fridge_start")
    builder.add_edge("handoff", END)
    runner = GraphRunner(
        builder.compile(checkpointer=InMemorySaver()), "dinner_plan", InMemoryJobLedger()
    )

    ordered = sorted(
        required,
        key=lambda item: bool(observations.get(item["ingredient_id"], {}).get("observed_in_video")),
    )
    household_id = "local-preview"
    job = runner.start(
        "video-confirmation",
        household_id,
        {"required_ingredients": ordered, "fridge_entry": "confirm"},
    )
    evidence = {
        item["ingredient_id"]: observations[item["ingredient_id"]]
        for item in ordered
        if item["ingredient_id"] in observations
    }
    question = job.pending
    if parent_answer is not None:
        job = runner.resume(
            job.job_id,
            household_id,
            "parent",
            job.version,
            parent_answer,
            actor_id="local-preview-parent",
        )
    return {
        "status": job.status,
        "question": question,
        "video_evidence": evidence,
        "result": job.result,
    }
