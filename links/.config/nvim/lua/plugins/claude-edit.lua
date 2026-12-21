-- Quick edits from an instruction, previewed before they apply (<leader>cq, via vq --edit)
return {
  dir = vim.fn.stdpath("config") .. "/lua/local/claude-edit",
  name = "claude-edit",
  virtual = true,
  lazy = false,
  config = function()
    require("claude.edit")
  end,
}
