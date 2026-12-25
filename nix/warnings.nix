{
  lib,
  evaluator,
}:
{
  source,
  packages ? {},
}: let
  read = name: default: let
    path = source + "/${name}";
  in
    if builtins.pathExists path
    then builtins.fromJSON (builtins.readFile path)
    else default;
  lock = read "flake.lock" {};
  tack = read ".tack/pins.lock.json" {};
  raw = read "uptrail.status.json" {
    version = 1;
    waits = [];
  };
  revision = name: let
    nodes = lock.nodes or {};
    root = lock.root or "root";
    key = nodes.${root}.inputs.${name} or "";
    node =
      if builtins.isString key
      then nodes.${key}.locked or {}
      else {};
    pin = tack.${name} or node;
    match = builtins.match ".*[?&]rev=([a-f0-9]+)(&.*)?" (pin.url or "");
  in
    pin.rev or (
      if match == null
      then null
      else builtins.head match
    );
  normalize = wait: let
    f = wait.fixed;
  in
    if f.kind == "revision" && revision f.input == f.revision
    then
      wait
      // {
        fixed = {
          kind = "always";
          detail = "included in the locked ${f.input}";
        };
      }
    else if f.kind == "review"
    then wait // {fixed = f // {kind = "always";};}
    else if f.kind == "pkg"
    then wait
    else null;
  pkgVersion = input: pkg: let
    check = builtins.tryEval (packages.${input}.${pkg}.version or null);
  in
    if check.success && builtins.isString check.value
    then check.value
    else null;
  messages = evaluator.evaluate {
    inherit lock pkgVersion;
    status = raw // {waits = builtins.filter (v: v != null) (map normalize (raw.waits or []));};
  };
  # Release signals alone never authorize removal.
  result = map (lib.replaceStrings ["; the workaround can go"] [". Review required"]) messages;
  checked = builtins.tryEval (builtins.deepSeq result result);
in
  if checked.success
  then checked.value
  else ["uptrail: check the maintainer status file"]
