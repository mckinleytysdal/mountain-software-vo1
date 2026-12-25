# Browser button: save this post

`capture-button/` is a small extension for Brave (or Chrome). Select the text of a post you are
reading, click the button, and the text and its link are saved to a file in
`Downloads/MountainCaptures`. The always-on service stores it within 10 minutes; by hand it is
`uv run mountain capture import`.

It acts only on a click, on the tab you clicked in. It never scrolls, opens pages, follows links,
reads cookies or sends anything (D94; `tests/test_capture.py` checks this).

Install: open `brave://extensions`, turn on Developer mode, choose **Load unpacked**, and pick the
folder. Use a copy outside the repo, because changing the git branch can remove the folder.

If Brave asks where to save each file, turn that off in `brave://settings/downloads`, or press Save
each time.
