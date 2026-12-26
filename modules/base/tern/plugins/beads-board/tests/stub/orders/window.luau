-- The real plugin beside its made-up `dispatch`. Copies, as Tern refuses files from outside a plugin's folder: a
-- scenario loads this plugin first and then both.
local dir = tern.plugin.dir
for _, name in { "plugin.toml", "host.luau", "window.luau", "link.luau", "board.luau", "actions.luau", "ui.luau", "board.css" } do
  local copy, text = dir .. "/../beads-board/" .. name, tern.fs.read(dir .. "/../../../" .. name)
  local ok, old = pcall(tern.fs.read, copy)
  if not ok or old ~= text then -- a write makes Tern load that plugin again, in the middle of a test
    tern.fs.write(copy, text)
  end
end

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
    "rest",
    "work",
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
