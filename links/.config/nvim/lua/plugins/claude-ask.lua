-- Quick Neovim questions answered from the cheatsheet (<leader>?, via vq)
return {
  dir = vim.fn.stdpath("config") .. "/lua/local/claude-ask",
  name = "claude-ask",
  virtual = true,
  lazy = false,
  config = function()
    require("claude.ask")
  end,
}
