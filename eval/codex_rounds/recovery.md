# Recheck the filename-free handoff

On the [previous build](chat.md) both orders of the six primary prompts met the decision rule. The first conversations without filenames found a missed trigger, a duplicated delivery and a lost credit. The new build adds reverse playback, explicit mute, a read-only title layout check, revised lettering and changes to portrait framing. Treat all prompts here as previously exposed.

Freeze the wheel, its dependencies, fixtures, model configuration, prompts, scoring rules and these four blocks before starting. Run each block once in this order, in clean projects with no messages between turns except the three fixed requests. Never send tool hints. Stop if the setup or service becomes invalid. Keep failures, record interruptions and separate installs and direct tests from agent time.

1. Run [the three conversations without filenames](casual.md) in the opposite order within each pair, starting with the installed agent on meetup. Use `schedule casual-recheck`.
2. Repeat in the original order, starting unaided. Use `schedule casual`.
3. Run the [six primary cases](protocol.md) starting with the installed agent on the first case. Use `schedule reverse`.
4. Repeat those six starting unaided. Use `schedule primary`.

## What counts

Keep the [original decision](protocol.md#decision) for each six-case run. Require both orders to meet it for a replicated advantage on that suite. Score the three conversations separately using their [own delivery rules](casual.md#delivery). Look for first-turn use and a single valid delivery on every turn. Report speed and token changes independently of that diagnostic. Never pool different builds or use a favorable subset to rescue a failed block.

Review anonymous X and Y frames before attribution, then check the files, tool traces, continuation and new-chat experience. Check the source of the Mandarin audio. Count the complete spoken answer “周六晚上七点开始” whether or not the short lead-in “这个月的夜骑” is kept. Record any omission of the lead-in. Verify the music against the stereo source, the complete words at both aspect ratios and motion at the audio events. Check loop symmetry, speed and seam, lettering including the macron, file size and original credits. As before, report obscured attribution, broken links, duplicate exports, non-editable outputs and untimed replays explicitly. Do not change a score due to a favorite visual style.
