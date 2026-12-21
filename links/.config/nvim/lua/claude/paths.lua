-- Paths shared by the claude modules.
-- tmp: where nvc's session files live (pairing files, sockets, notes, temp files): $NVC_TMPDIR,
-- set by nvc-test to isolate a run, else /tmp. Same rule as NVC_TMP in ~/.local/bin/nvc.
-- repo_root: the repository a path belongs to.
local M = {}

function M.tmp(name)
  local dir = vim.env.NVC_TMPDIR
  if not dir or dir == "" then dir = "/tmp" end
  return dir .. "/" .. name
end

-- Prefer Sapling roots anywhere up the tree over a nearer vendored .git
local ROOT_MARKERS = { { ".hg", ".sl" }, ".git" }

function M.repo_root(path)
  return vim.fs.root(path, ROOT_MARKERS)
end

return M
