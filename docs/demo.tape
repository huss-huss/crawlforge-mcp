# Render from the repo root: `vhs docs/demo.tape`
Output docs/demo.gif
Set Shell "bash"
Set FontSize 14
Set Width 1200
Set Height 440
Set Padding 20
Set Theme "Catppuccin Mocha"
Set TypingSpeed 35ms

Hide
Type "export PS1='$ ' PATH=$PWD/.venv/bin:$PATH; clear" Enter
Show

Type "python examples/demo.py" Enter
Wait+Screen@90s /refused/
Sleep 5s
