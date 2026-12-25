{
  pkgs,
  evaluator,
}: let
  evaluate = import ./warnings.nix {
    inherit (pkgs) lib;
    inherit evaluator;
  };
  warnings = version:
    evaluate {
      source = ./fixtures;
      packages.nixpkgs.yq-go = {inherit version;};
    };
  result = warnings "4.55.1";
in
  assert builtins.length (warnings "4.54.0") == 2;
  assert builtins.length result == 3;
  assert builtins.all (pkgs.lib.hasInfix "Review required") result;
  assert evaluate {source = ./empty;} == [];
    pkgs.runCommand "upstream-warnings" {} "touch $out"
