import sys, os
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from visualizer_engine import PRESENT_BASE_RATE, VisualizerEngine


def test_beta14_visualizer():
    assert 4.8 <= PRESENT_BASE_RATE <= 5.2, PRESENT_BASE_RATE
    assert VisualizerEngine.DT == 1/15
    # display snap removed
    src=open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),'native_ui/screens/watch.py')).read()
    assert 'cx + dx / d * 3.1,\n                                           cy' not in src
    assert 'NEVER snap puck' in src
    print('beta14 visualizer ok', PRESENT_BASE_RATE)


if __name__ == "__main__":
    test_beta14_visualizer()
