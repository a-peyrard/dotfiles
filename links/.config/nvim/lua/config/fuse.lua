-- FUSE mounts (virtual source-control checkouts, the gdrive mount): walking a tree on or above
-- one fetches every file's metadata from the network and loads the devserver. Code that walks a
-- whole tree (the explorer's search runs fd over its root) asks touches() first.
local M = {}

M.mounts_file = "/proc/self/mounts" -- nvc-test points it at a fake listing

-- Mount points of type "fuse" (virtual checkouts) or "fuse.<name>" (rclone, gvfs); "fusectl" is not one
local function fuse_mounts()
  local points = {}
  for line in io.lines(M.mounts_file) do
    local point, fstype = line:match("^%S+ (%S+) (%S+)")
    if point and (fstype == "fuse" or fstype:match("^fuse%.")) then
      table.insert(points, (point:gsub("\\040", " ")))
    end
  end
  return points
end

-- Is path on a FUSE mount, or does one live under it?
function M.touches(path)
  path = vim.uv.fs_realpath(path) or path
  local below = path == "/" and "/" or path .. "/"
  for _, point in ipairs(fuse_mounts()) do
    if point == path or vim.startswith(path, point .. "/") or vim.startswith(point, below) then
      return true
    end
  end
  return false
end

return M
