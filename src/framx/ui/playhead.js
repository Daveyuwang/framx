// A second seek while the first is decoding can leave a paused browser stuck on the old picture.
// Move the playhead on every key, but ask for just the latest picture when the player is ready.
export function createPlayhead(video) {
  let requested = 0, landed = null, waiting = null;

  function move() {
    if (waiting === null || video.seeking) return;
    const target = waiting;
    waiting = null;
    if (Math.abs(video.currentTime - target) > .000001) video.currentTime = target;
    landed = video.currentTime;
  }
  video.addEventListener("seeked", move);

  function seek(t, picture = t) {
    requested = t;
    waiting = picture;
    move();
  }
  function time() {
    // A small nudge into the requested frame must not add up over successive seeks.
    if (waiting !== null || (video.paused && video.currentTime === landed)) return requested;
    return video.currentTime || 0;
  }
  function reset() { waiting = landed = null; }
  return { seek, time, reset };
}
