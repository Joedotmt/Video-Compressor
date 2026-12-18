"""Play checked tracks together, using the video player as the clock."""
from PySide6.QtCore import QObject, QTimer, QUrl
from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer


class PreviewAudio(QObject):
    def __init__(self, video):
        super().__init__(video)
        self.video = video
        self.tracks = ()
        self.extra = {}
        self.volume = 1.0
        self.timer = QTimer(self, interval=250)
        self.timer.timeout.connect(self.sync)
        video.playingChanged.connect(self.playing_changed)

    def clear(self):
        self.timer.stop()
        self.tracks = ()
        for index in list(self.extra):
            self.remove(index)

    def remove(self, index):
        player = self.extra.pop(index)
        player.stop()
        player.setSource(QUrl())
        player.deleteLater()

    def select(self, tracks):
        # Qt decodes one audio stream per player. Use the existing video
        # player for the first one and audio-only players for additional ones.
        self.tracks = tracks
        for index in list(self.extra):
            if index not in tracks[1:]:
                self.remove(index)
        self.video.setActiveAudioTrack(tracks[0] if tracks else -1)
        for index in tracks[1:]:
            if index in self.extra:
                continue
            player = QMediaPlayer(self)
            self.extra[index] = player
            player.mediaStatusChanged.connect(self.loaded)
            player.setSource(self.video.source())
        if self.video.isPlaying():
            if tracks:
                self.attach_output(self.video)
            # Loading players join the current position in loaded(). Keep the
            # others running without a seek each time a checkbox changes.
            if self.extra:
                self.timer.start()
            else:
                self.timer.stop()
        self.set_volume(self.volume)

    def loaded(self, status):
        if status != QMediaPlayer.LoadedMedia:
            return
        player = self.sender()
        for index, extra in self.extra.items():
            if player is extra:
                player.mediaStatusChanged.disconnect(self.loaded)
                player.setActiveVideoTrack(-1)
                player.setActiveAudioTrack(index)
                self.sync()
                break

    def set_volume(self, value):
        self.volume = value
        # Share the available headroom between tracks to avoid clipping.
        gain = value / len(self.tracks) if self.tracks else 0
        for player in (self.video, *self.extra.values()):
            if player.audioOutput():
                player.audioOutput().setVolume(gain)

    def attach_output(self, player):
        if not player.audioOutput():
            output = QAudioOutput(player)
            output.setVolume(self.volume / len(self.tracks))
            player.setAudioOutput(output)

    def playing_changed(self, playing):
        if playing and self.extra:
            # A short track can have finished before the video. A fresh play
            # after seeking back must also restart those finished players.
            self.sync(seek=True)
            self.timer.start()
        else:
            self.timer.stop()
            for player in self.extra.values():
                if player.isPlaying():
                    player.pause()

    def sync(self, seek=False):
        if not self.video.isPlaying():
            return
        position = self.video.position()
        for player in self.extra.values():
            if player.mediaStatus() in (QMediaPlayer.LoadingMedia, QMediaPlayer.InvalidMedia):
                continue
            if player.mediaStatus() == QMediaPlayer.EndOfMedia and not seek:
                continue
            if seek or not player.isPlaying() or abs(player.position() - position) > 60:
                player.setPosition(position)
            if not player.isPlaying():
                self.attach_output(player)
                player.play()
