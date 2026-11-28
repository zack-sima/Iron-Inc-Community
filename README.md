<p align="center"><img src="Branding/Steam/header_capsule.png" alt="Iron Inc" width="620"></p>

# Iron Inc Community Kit

Models, animations, icons, logos and screenshots from [Iron Inc](https://store.steampowered.com/app/2791260/).
Use them to make videos, thumbnails, wiki pages, guides, renders and fan art. The terms are short and
are in [LICENSE.md](LICENSE.md).

Everything here comes straight from the game's own files and is updated as the game changes.

## What's here

| Folder | Contents | Format |
| --- | --- | --- |
| `Models/Buildings` | Machines, belts, pipes, power, defences, launch pads | `.blend` |
| `Models/Entities` | Player bot, drones, enemy bots, tank, train | `.blend` |
| `Models/Items` | Belt items, ores, ammo | `.blend` |
| `Models/Space` | Rockets, probes, warships, planets | `.blend` |
| `Models/Prototypes` | Endgame buildings and enemy tiers | `.blend` |
| `Models/Other` | Geyser, rocks, pine tree, cables, rails, scanner | `.blend` |
| `Models/Terrain` | Dunes, ground, rock textures | `.blend`, `.png` |
| `Models/VFX` | Smoke, muzzle flash, nuke, laser and fire textures | `.blend`, `.png` |
| `Models/Texture` | Colour palettes the models use | `.png` |
| `Exports` | Animated machines, units and ships in their in-game colours, ready to render | `.glb` |
| `Animations` | Machine, ship and unit animations | Unity `.anim` / `.controller` |
| `Icons` | Buildings, items, fluids, ships, stars, sectors, achievements | `.png` |
| `Branding/Source` | Logo with transparency, logo plaque, key-art backgrounds | `.png`, `.webp` |
| `Branding/Steam` | Store capsules, library hero and library logo | `.png` |
| `Screenshots/Store` | 4K store screenshots | `.png` |
| `Screenshots/Almanac`, `Tutorial`, `Campaign` | In-game pictures and short clips from the game's guides | `.png`, `.mp4` |

## Opening the models

- Use [Blender](https://www.blender.org/download/) 4.4 or newer. Most files were saved in 4.4.
- Colours come from the small palette images in `Models/Texture`. If a model opens pink, use
  **File › External Data › Find Missing Files** and pick the `Models/Texture` folder.
- In the game, models are drawn with toon shading, outlines and the game's own lighting, so a plain
  Blender render looks flatter than the game.
- A few cargo rockets use a crate texture that isn't included; those panels show pink.

## Animated models

`Exports/Buildings`, `Exports/Entities` and `Exports/Space` hold one `.glb` file per machine, unit or
ship: the model as the game draws it, its looping animation and its in-game colours. Open them in
Blender with **File › Import › glTF 2.0**, or in any engine or viewer that reads glTF.

- The clip is called `Loop` and plays at game speed. Turrets that rise or unfold call it `Activate`.
- Colours are the game's flat paints and metals. Toon shading, outlines and lighting aren't included.
- Units come assembled: a tank with its turrets, a warship with its gun turrets.

The raw Unity clips are in `Animations`; [Animations/README.md](Animations/README.md) explains how to
read them.

## Credit

Credit is appreciated, but not required: *Iron Inc by Segment Games*.

## Questions and requests

Missing something you need for a video or the wiki? Open an issue.
