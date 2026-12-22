from PySide6.QtWidgets import QLabel

from pyggy.ui.main_window import MainWindow


def test_main_window_opens(qtbot):
    window = MainWindow()
    qtbot.addWidget(window)
    window.show()
    assert window.windowTitle() == "pyggy"
    assert window.findChild(QLabel, "greeting") is not None
