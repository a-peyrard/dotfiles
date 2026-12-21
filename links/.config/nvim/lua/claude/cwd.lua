-- Tab-local cwd for the files nvc opens and highlights: a file from another repo moves the tab
-- to that repo's root, so the explorer, pickers and notes work in the repo Claude is showing.
-- A file in the tab's repo, or in no repo, leaves the cwd alone.
local paths = require("claude.paths")

local M = {}

function M.follow(file)
  local root = paths.repo_root(file)
  if root and root ~= paths.repo_root(vim.fn.getcwd()) then
    vim.cmd.tcd(vim.fn.fnameescape(root))
  end
  return "ok"
end

return M
