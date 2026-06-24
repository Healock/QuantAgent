from quantagent.services.bot import manager


def test_experimental_bot_manager_is_explicitly_marked_demo():
    assert manager.EXPERIMENTAL_DEMO_MANAGER is True
    assert manager.MockOpenClawAgent is manager.DemoOpenClawAgent
