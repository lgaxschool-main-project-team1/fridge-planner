"""#329·#351: registered stock reaches R3 ranking only through the Worker switch."""

from test_menu_choice import FakeTools, start


def rank_call(tools):
    [kwargs] = [kw for name, kw in tools.calls if name == "rank_menus"]
    return kwargs


class StockTools(FakeTools):
    def __init__(self, stock, **kw):
        super().__init__(**kw)
        self.stock = stock

    def load_ranking_stock(self):
        return self.stock


def test_recent_stock_is_passed_once_to_rank_menus():
    stock = [{"ingredient_id": "tofu", "present": True}]
    tools = StockTools(stock)
    runner, job = start(tools)

    assert rank_call(tools)["stock"] == stock
    values = runner._graph.get_state({"configurable": {"thread_id": job.job_id}}).values
    assert values["ranking_stock_count"] == 1
    assert job.pending["kind"] == "choose_menu"


def test_without_stock_the_call_is_unchanged():
    for tools in (FakeTools(), StockTools(None), StockTools([])):
        start(tools)
        assert "stock" not in rank_call(tools)


class BrokenStockTools(FakeTools):
    def load_ranking_stock(self):
        raise TypeError("unexpected stock row")


def test_a_stock_failure_never_blocks_the_dinner_plan():
    tools = BrokenStockTools()
    _, job = start(tools)

    assert "stock" not in rank_call(tools)
    assert job.pending["kind"] == "choose_menu"
