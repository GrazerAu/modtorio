# What the licence covers

| Material | Owner | Terms |
|---|---|---|
| Scripts, notes, the viewer page and the skill in this folder | GrazerAu | MIT, in [LICENSE](LICENSE) |
| What each part probably sounds like, in `library/guesses.json` | GrazerAu | MIT. An audio model made these guesses |
| Factorio names and file paths, and which prototype plays which file, in `library/uses.json` | Wube Software Ltd. | Listed as facts about the game's files. The MIT licence claims nothing over them |
| Every sound that `scripts/sound.py` cuts from the game on your computer | Wube Software Ltd. | The [Factorio Terms of Service](https://www.factorio.com/terms-of-service). The MIT licence does not apply |
| Sounds you add | Their authors | The licence you record with `sound.py add` |

This plugin contains no Factorio sound. It is not made, endorsed or supported by Wube Software.

`scripts/screen.py` can download two models that are not part of this plugin:
[AST](https://huggingface.co/MIT/ast-finetuned-audioset-10-10-0.4593) (BSD 3-Clause) and
[CLAP](https://huggingface.co/laion/clap-htsat-unfused) (Apache 2.0).

## Using the sounds

These quotes come from the Terms of Service last updated on 10 October 2024. Read the current
terms before you publish.

- In a mod: "Any adaptations or works derived from the Factorio assets are permitted to be included
  and distributed as part of your mod. However Wube Software Ltd. still retains all rights and license
  to these assets and the work derived from them, and reserves the right to request removal of these
  assets from your mod."
- The game's files: "You are not allowed to copy, transfer or distribute the game, its hacked or
  otherwise altered versions, any of its parts or any of the paid content."
- From videos of the game: "You are not allowed to extract assets from our content and distribute those
  separately (e.g. sound effects, graphics, music)."
- Your own work: "If you distribute or otherwise publish your derivative works or modifications of the
  source code or / and art assets, you automatically grant to Wube Software Ltd. the irrevocable,
  perpetual, royalty free, sublicensable right and license" to use them in any way it considers
  appropriate. You also agree never to assert moral rights in them against Wube.
- For money: "Any commercial use of the Factorio source code, art assets or other affiliated assets is
  subject to express consent of Wube Software Ltd."

Keep the built library on your computer. Do not commit it to a public repository or share it as a
sound pack. Do not put a mod's cut sounds under MIT, Creative Commons or another licence of your own,
because Wube keeps the rights to them. A mod can carry a line like this:

> Code: MIT. Sounds made from Factorio sounds are © Wube Software Ltd. and are used under the
> Factorio Terms of Service.

Where a layer plays a whole game file, `sound.py wire` names it by its game path, so the mod ships no
copy. It refuses a Space Age sound when the mod does not require Space Age.
