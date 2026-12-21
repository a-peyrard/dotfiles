-- Bootstrap lazy.nvim
local lazypath = vim.fn.stdpath("data") .. "/lazy/lazy.nvim"
if not (vim.uv or vim.loop).fs_stat(lazypath) then
  local lazyrepo = "https://github.com/folke/lazy.nvim.git"
  local out = vim.fn.system({ "git", "clone", "--filter=blob:none", "--branch=stable", lazyrepo, lazypath })
  if vim.v.shell_error ~= 0 then
    vim.api.nvim_echo({
      { "Failed to clone lazy.nvim:\n", "ErrorMsg" },
      { out, "WarningMsg" },
      { "\nPress any key to exit..." },
    }, true, {})
    vim.fn.getchar()
    os.exit(1)
  end
end
vim.opt.rtp:prepend(lazypath)

-- lazy's rtp reset adds <prefix>/lib64/nvim whenever <prefix>/lib64 exists, but nvim keeps the
-- parsers it ships (markdown, vimdoc...) in <prefix>/lib/nvim
local nvim_lib = vim.fn.fnamemodify(vim.v.progpath, ":p:h:h") .. "/lib/nvim"

-- Setup lazy.nvim
require("lazy").setup({
  spec = {
    -- Import all plugin specs from lua/plugins/
    { import = "plugins" },
  },
  checker = { enabled = true }, -- Automatically check for plugin updates
  rocks = { enabled = false }, -- No plugins need luarocks
  git = {
    -- Use HTTPS instead of SSH for Git clones
    url_format = "https://github.com/%s.git",
  },
  performance = {
    rtp = {
      paths = (vim.uv or vim.loop).fs_stat(nvim_lib) and { nvim_lib } or {},
      disabled_plugins = {
        "gzip",
        "tarPlugin",
        "tohtml",
        "tutor",
        "zipPlugin",
      },
    },
  },
})
