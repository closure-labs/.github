{
  description = "Closure Labs upstream monitoring tools";
  inputs = {
    uptrail.url = "github:smallv-aaron/uptrail/975d9aaf22c8cf9c528c80c7565135c19cb19254";
    nixpkgs.follows = "uptrail/nixpkgs";
  };
  outputs = {
    self,
    nixpkgs,
    uptrail,
  }: let
    system = "x86_64-linux";
    pkgs = nixpkgs.legacyPackages.${system};
    warnings = import ./nix/warnings.nix {
      inherit (nixpkgs) lib;
      evaluator = uptrail.lib;
    };
    module = {
      config,
      lib,
      ...
    }: let
      cfg = config.closureLabs.upstream;
    in {
      options.closureLabs.upstream = {
        enable = lib.mkEnableOption "Closure Labs maintainer warnings";
        source = lib.mkOption {type = lib.types.path;};
        packages = lib.mkOption {
          type = lib.types.lazyAttrsOf lib.types.raw;
          default = {};
        };
      };
      config.warnings = lib.mkIf cfg.enable (warnings {inherit (cfg) source packages;});
    };
  in {
    lib = {inherit warnings;};
    nixosModules.default = module;
    homeManagerModules.default = module;
    packages.${system} = {
      uptrail = uptrail.packages.${system}.default;
      nvchecker = pkgs.nvchecker;
      default = pkgs.symlinkJoin {
        name = "upstream-tools";
        paths = [uptrail.packages.${system}.default pkgs.nvchecker];
      };
    };
    checks.${system}.warnings = import ./nix/test.nix {
      inherit pkgs;
      evaluator = uptrail.lib;
    };
  };
}
