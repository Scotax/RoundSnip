"""Interactive Windows example using the same pipeline as clipper.py."""

from pathlib import Path
import sys

import clipper


def choose_video():
    from tkinter import Tk, filedialog
    root = Tk()
    root.withdraw()
    try:
        return filedialog.askopenfilename(
            title="Choose a recording",
            filetypes=[("Recordings", "*.mp4 *.mov *.mkv *.webm"), ("All files", "*.*")],
        )
    finally:
        root.destroy()


def start(video):
    if not video:
        return
    print(f"Recording  {Path(video).name}")
    games = {"": "auto", "1": "valorant", "2": "apex"}
    game = input("Press Enter for auto detection, 1 for VALORANT or 2 for Apex > ").strip()
    if game not in games:
        raise ValueError("Choose Enter, 1 or 2")
    minimum = input("Minimum events per clip [1 for VALORANT rounds, otherwise 3] > ").strip()
    if minimum and not 1 <= int(minimum) <= 10:
        raise ValueError("Choose a minimum between 1 and 10")
    result = clipper.main([video, "--game", games[game]] + (["--min-events", minimum] if minimum else []))
    clips = result["clips"]
    print(f"\nFound {len(clips)} suggested clips.")
    if not clips:
        print("Check the game selection or try a smaller minimum.")
        return
    for index, clip in enumerate(clips, 1):
        label = f"M{clip['match']} R{clip['round']:02d}    " if clip.get("round") else ""
        print(f"  {index:3}    {label}{clip['start']:.2f} to {clip['end']:.2f} seconds"
              f"    {len(clip['event_ids'])} events")
    pick = input("Export all with Enter, choose numbers like 1,3 or type q to skip > ").strip()
    if pick.lower() == "q":
        return
    if pick:
        indices = list(dict.fromkeys(int(x) for x in pick.split(",")))
        if any(i < 1 or i > len(clips) for i in indices):
            raise ValueError("Choose clip numbers from the list")
        clips = [clips[i - 1] for i in indices]
    folder = Path(result["plan"]).parent
    print(f"Rendering {len(clips)} clips...")
    for path in clipper.export_clips(video, clips, folder):
        print(f"Saved {path}")


if __name__ == "__main__":
    try:
        start(sys.argv[1] if len(sys.argv) > 1 else choose_video())
    except (ValueError, OSError, RuntimeError) as exc:
        sys.exit(f"Clipping failed: {exc}")
