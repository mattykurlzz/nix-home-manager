{
  pkgs,
  role,
  ...
}:

{
  home.packages = with pkgs; [
    ollama
    git
    git-xet
    git-lfs
  ];
}
