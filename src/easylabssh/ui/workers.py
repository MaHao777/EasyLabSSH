from itertools import count

from PySide6.QtCore import QObject, QRunnable, QThreadPool, Qt, Signal, Slot


class Work(QRunnable):
    def __init__(self, token, function, dispatcher):
        super().__init__()
        self.token = token
        self.function = function
        self.dispatcher = dispatcher

    def run(self):
        try:
            result = self.function()
        except Exception as error:
            self.dispatcher.finished.emit(self.token, None, error)
        else:
            self.dispatcher.finished.emit(self.token, result, None)


class Workers(QObject):
    finished = Signal(int, object, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.pool = QThreadPool(self)
        self.pool.setMaxThreadCount(6)
        self.tokens = count()
        self.callbacks = {}
        self.finished.connect(self._deliver, Qt.ConnectionType.QueuedConnection)

    def run(self, function, success, failure):
        token = next(self.tokens)
        self.callbacks[token] = (success, failure)
        self.pool.start(Work(token, function, self))

    @Slot(int, object, object)
    def _deliver(self, token, result, error):
        success, failure = self.callbacks.pop(token)
        if error is None:
            success(result)
        else:
            failure(error)
