## My Workbench

My own vim folder, dotfiles and handy scripts.
[Plug](https://github.com/junegunn/vim-plug) is used for vim plugins.  You can
install (or refresh) symlinks to the workbench with;

```
$ cd workbench
$ ./bin/benchpress
```

### The Toolbelt

* Vim
* Tmux
* ZSH
* Dot files
* Global git hooks and custom merges

### Tmux

The `tmux/` directory contains various segments for my tmux status bar, and a custom theme. It all comes together to look something like this;

![tmux theme status bar screenshot](https://raw.githubusercontent.com/matthutchinson/workbench/main/tmux/themeshot.png)

### Git prompt

Git information is collected asynchronously using zsh's built-in `zpty` and ZLE
modules. The prompt remains editable while status is loading. A new command,
directory change, shell reload or exit disposes of outstanding work; results are
accepted only for the request and directory that produced them. Redraws coalesce,
and blank Enter presses reuse results for up to one second.

The collector does not take optional Git index locks. It parses status once with
zsh builtins and caches the last commit's timestamp until HEAD changes (the age
still advances). `worldpath` is cached per working directory, including across
async prompt redraws. There are no new packages or daemons to install.

Unresolved conflicts appear as a white `!` in a red changes segment, taking
priority over the normal staged, modified and untracked colours. Other files
still keep their indicators; resolving and staging the conflict restores the
normal staged indicator and colour.

Tmux uses the active pane's `@workbench_vcs` option rather than a session-wide Git
status. Focusing a pane no longer launches a shell/Git scan. After updating these
files, **open a new shell and reload tmux** with `tmux source-file ~/.tmux.conf`
in each existing session (this also clears the old session-local status override).
Replace or restart older shell panes when their jobs allow: an old in-memory
prompt can otherwise recreate its session-wide override after the reload.
If an older tmux server still has the removed pane-focus hook registered, run
`tmux set-hook -gu pane-focus-in` once before reloading. Removing its config line
does not unregister a hook in a running server.

If publishing Git status to tmux fails, the prompt shows the actual error and
suggests `tmux-repair-socket`. Identical failures are reported once until a
successful update. Run the helper manually in the affected shell: it validates
the original server PID, preserves any replacement socket (printing its access
command), and uses `SIGUSR1` to recreate the original socket without restarting
sessions. It verifies the server and pane before reporting recovery. It refuses
non-socket paths, symlinks, and missing parent directories. To load this update
in an existing shell, run `source ~/.zsh/vcs_info`; new shells load it automatically.

Display data is not a command API: `gg` and `glm` resolve the current branch when
invoked, rather than using a cached `$BR`. They refuse detached HEADs instead of
operating on an old branch.

Run regression tests (Python standard library, zsh and Git; tmux tests run on a
private test server):

```sh
python3 -B -m unittest discover -s tests -v
```

Measure foreground latency and time until the result is ready from any Git
checkout. An optional second argument selects an older `vcs_info` file for a
before/after comparison; the benchmark does not change branches or live tmux:

```sh
zsh -f /path/to/workbench/tests/benchmark_git_prompt.zsh 10
```

### Disclaimer

I change and commit to this toolbox regularly.  In some rare occasions it might
be in a broken state.  If you intend to use this repository yourself, its
probably better if you fork it.

### Related Links

* [Workbench](http://matthutchinson.github.com/workbench)
* [matthewhutchinson.net](http://matthewhutchinson.net)
