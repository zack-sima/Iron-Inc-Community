# Animations

These are the game's Unity animation files, copied as they are. Both kinds are plain-text YAML.
To render a machine moving, start from the ready-made `.glb` files in [Exports](../Exports) instead.

| Folder | Contents |
| --- | --- |
| `Clips` | One looping clip per machine or ship, such as `SteamEngine.anim` |
| `Controllers` | State machines that pick a clip (idle, working) for each machine |
| `RocketPad` | The trade platform's arm, gantry and rocket landings |
| `Units` | Bomber drone, gatling bot, sniper drone and turrets |

## Reading a clip

Each curve in an `.anim` file animates one part of the model. The section it sits in says what moves:

| Section | Animates |
| --- | --- |
| `m_PositionCurves` | Position in metres |
| `m_EulerCurves` | Rotation in degrees |
| `m_ScaleCurves` | Scale |
| `m_FloatCurves` with `attribute: m_IsActive` | Shows (1) or hides (0) the part |

- `path` names the part, such as `steamEngine/Fan/GameObject`. Most names match objects in the
  model's `.blend` file in `Models/`. Some paths go through pivot objects that exist only in the game.
- Each keyframe has a `time` in seconds and a `value`.
- `m_StopTime` is the clip length, and `m_LoopTime: 1` means it loops.

`m_EditorCurves` and `m_EulerEditorCurves` repeat the same keyframes one axis at a time, and
`m_ClipBindingConstant` is Unity's lookup table. You can ignore them.

Unity counts Y as up, while Blender counts Z as up. Convert positions and rotations before keying
them onto a Blender model.
