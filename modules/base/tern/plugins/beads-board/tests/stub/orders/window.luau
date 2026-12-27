for _, what in
  {
    "many",
    "change",
    "gone",
    "error",
    "says",
    "wake",
    "replace",
    "finish",
    "task",
    "merge",
    "silent",
    "offline",
    "memory",
    "github",
    "limit",
    "unlimit",
  }
do
  tern.command({
    id = what,
    title = "Stub: " .. what,
    run = function()
      local script =
        'mkdir -p "$TERN_PLUGIN_DATA/../beads-board"; echo "\\"$1\\"" >> "$TERN_PLUGIN_DATA/../beads-board/do"'
      tern.process.run({ "sh", "-c", script, "sh", what }, function() end)
    end,
  })
end
