// Test double for the YouTube IFrame API (https://www.youtube.com/iframe_api).
// Browser tests serve this file at that URL so music works offline and is observable:
// window.__fakeYT is the player instance.
(function () {
    "use strict";
    var PlayerState = { UNSTARTED: -1, ENDED: 0, PLAYING: 1, PAUSED: 2, BUFFERING: 3, CUED: 5 };
    function Player(elementId, opts) {
        this.opts = opts || {};
        this.state = PlayerState.UNSTARTED;
        this.videoId = null;
        this.volume = 100;
        this.muted = false;
        this.offset = 0;
        this.startedAt = 0;
        this.loads = [];
        window.__fakeYT = this;
        var self = this;
        setTimeout(function () {
            var ev = self.opts.events || {};
            if (ev.onReady) ev.onReady({ target: self });
        }, 60);
    }
    Player.prototype._emit = function (state) {
        if (state === PlayerState.PLAYING) this.startedAt = Date.now() - this.offset * 1000;
        this.state = state;
        var ev = this.opts.events || {};
        if (ev.onStateChange) ev.onStateChange({ data: state, target: this });
    };
    Player.prototype.loadVideoById = function (id) {
        this.videoId = typeof id === "object" ? id.videoId : id;
        this.loads.push(this.videoId);
        this.offset = 0;
        this._emit(PlayerState.PLAYING);
    };
    Player.prototype.playVideo = function () { this._emit(PlayerState.PLAYING); };
    Player.prototype.pauseVideo = function () { this.offset = this.getCurrentTime(); this._emit(PlayerState.PAUSED); };
    Player.prototype.getPlayerState = function () { return this.state; };
    Player.prototype.getCurrentTime = function () {
        return this.state === PlayerState.PLAYING ? Math.min(215, (Date.now() - this.startedAt) / 1000) : this.offset;
    };
    Player.prototype.getDuration = function () { return this.videoId ? 215 : 0; };
    Player.prototype.seekTo = function (s) { this.offset = s; this.startedAt = Date.now() - s * 1000; };
    Player.prototype.setVolume = function (v) { this.volume = v; };
    Player.prototype.getVolume = function () { return this.volume; };
    Player.prototype.mute = function () { this.muted = true; };
    Player.prototype.unMute = function () { this.muted = false; };
    Player.prototype.isMuted = function () { return this.muted; };
    Player.prototype.fail = function (code) {
        this.state = PlayerState.UNSTARTED;
        var ev = this.opts.events || {};
        if (ev.onError) ev.onError({ data: code || 150, target: this });
    };
    window.YT = { Player: Player, PlayerState: PlayerState };
    setTimeout(function () { if (typeof window.onYouTubeIframeAPIReady === "function") window.onYouTubeIframeAPIReady(); }, 20);
})();
