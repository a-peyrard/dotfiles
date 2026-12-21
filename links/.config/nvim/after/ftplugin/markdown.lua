-- Enter / double-click open the link or path under the cursor (config/markdown_links.lua)
require("config.markdown_links").attach(0)

-- Both maps exist whenever this undo runs (they're set just above), so the unmaps can't fail:
-- a failing sil! unmap would still print through nvc expr (the markdown E31, 2026-11-29)
vim.b.undo_ftplugin = (vim.b.undo_ftplugin or "") .. "\n nunmap <buffer> <CR>\n nunmap <buffer> <2-LeftMouse>"
