-- The real one. A symlink like those beside it does not work: `require` refuses files outside the plugin's folder.
local dir = tern.plugin.dir
return assert(loadstring(tern.fs.read(dir .. "/../../../link.luau"), "@" .. dir .. "/link.luau"))()
