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
    "takes",
    "plans",
    "asks",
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

-- As ctrl+h does; the scenarios have no key for it.
tern.command({
  id = "to-list",
  title = "Focus the list",
  run = function(cx)
    for _, pane in cx.session:panes() do
      if pane.block == "beads-board.list" and pane.tab == cx.session:tab_of(cx.session:focused() :: number) then
        cx.layout:focus(pane.pane)
      end
    end
  end,
})

tern.command({
  id = "close",
  title = "Close the pane with the focus",
  run = function(cx)
    cx.layout:close(cx.session:focused() :: number)
  end,
})
