# Moving groups

Read before full review of an animated building, when planning several mechanisms or
cycles, or when shortening a loop.

## Motion check

Run `forge diag motion <build> --source <candidate.blend>` before the first full review. It
renders nothing. Settle these in the model, since each one changed later means another full render:

- A visible tooth, spoke or bolt that moves over half its spacing per picture: slow it down or
  give it fewer.
- A part whose repeats do not divide the loop: use the nearest count the tool prints, such as four
  buckets in place of five, and give the loose items it carries the same repeat. On an approved
  model show the owner a before and after first.
- A part that moves under a pixel per picture everywhere: compare half the frames at game zoom.
- An animated glow: list it in `split_passes` and `crop_passes`. Keep its frames, because the light
  it casts on the body has to move.

Record the result and each accepted exception in `log.md`.

## Loop closure

If edits change the end poses, turns or timing of a loop, check the saved candidate before
approval. For `<count>` add two renders for each animated pass in each view that uses it.

`python scripts/background.py --frames <count> -b --python-exit-code 1 -P scripts/loop_seam.py -- --build <build> --source <candidate.blend>`

This compares the opening pose with the pose one frame past the last. If it fails, fix the
mismatch and rerun the check. Watch the last frame lead into the first at game speed to judge
the timing. Keep the production seam check.

## One layer per mechanism

`moving_groups=MovingGroups((MovingGroup(name, box), ...), rest="hold")` ships one layer per
mechanism, so no cut runs through a gear. Each layer costs drawing time on every machine on
screen, so group parts that overlap or work together and separate those on opposite sides.

1. Take each part's box and overlap from the motion check. Boxes are in tiles from the entity
   centre, y down.
2. On a new model declare them before the full render. On one already rendered try them first with
   `forge diag split-sheet` and its `--group` on the packed full sheet, whose shift is in
   `sheet-metadata.json`, because editing the build file renders it again.
3. Set `rest="hold"` only after looking at the `-held.png` it writes. Widen a box or add a group
   for red patches that are a real part or its shadow, and for half of a part that shakes.
   `rest="cut"` keeps that movement in extra layers.
4. Set a group's `cycle` only where packing prints few wrong pixels at that length and the loop
   looks right in game. Loose stones, wear and crossing shadows break a repeat the model shows.
