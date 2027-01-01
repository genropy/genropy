# Standalone Bag classes

GenroPy can use the published `genro-bag` libraries in place of its own Bag classes.
The feature is experimental. Each switch is off by default.

## Switches

Put the switches in `instanceconfig.xml`, under `<experimental>`:

```xml
<experimental>
    <bag implementation="genro-bag"/>
    <bag_js implementation="genro-bag-js-mixin"/>
    <bag_transport format="tytx"/>
</experimental>
```

| Switch | Default | Effect |
| --- | --- | --- |
| `bag@implementation` | `legacy` | `genro-bag` selects the Python classes of the process |
| `bag_js@implementation` | `legacy` | `genro-bag-js-mixin` selects the JavaScript classes of the pages |
| `bag_transport@format` | `xml` | `tytx` sends the RPC answers and the Bag parameters as TYTX JSON |

The `tytx` format needs the other two switches and the `fetch` HTTP transport.
GenroPy stops with an error when one of them is missing.

To use the Python classes:

1. Install the optional dependency: `pip install "genropy[genro-bag]"`.
2. Delete the saved pickles of the instance. The new classes cannot read the old pickles.
3. Restart the daemon and all the processes of the instance.

Do steps 2 and 3 again when you go back to `legacy`.

## Selection of the Python classes

`import gnr` reads `bag@implementation` before it imports other framework modules.
The selection is for the full process and does not change after the start.

- `gnr/_bag_mode.py` finds `instanceconfig.xml` with the standard library only.
  The usual resolver, `gnr.app.pathresolver`, imports `Bag`, so it cannot run first.
- Set `GNR_INSTANCE_CONFIG` to the path of the file when the instance name is ambiguous.
- The `--xpr` option comes after the selection. It cannot change `bag@implementation`.
- In `genro-bag` mode, `gnr.core.gnrbag` is a facade (`gnr/core/nativebag.py`).
  Its classes are subclasses of the library classes. Other code in the process can
  use the library classes without change.

## Selection of the JavaScript classes

The page loads `genro_bagjs_bundle.js` and `gnrbag_mixin.js` in place of `gnrbag.js`.
The bundle comes from the published packages. To build it:

```sh
cd gnrjs/bag_bundle
npm ci
npm run build
```

The JavaScript workflow builds the bundle again and compares it with the committed file.

## Transport

The server sends `{"rows": [[parent, label, tag, value, attributes], ...]}` as TYTX JSON.
The content type is `application/vnd.genro.bag+tytx`.
A Bag parameter of the client ends with `::BAGTYTX`.
The server refuses a parameter that contains a resolver.

## Differences from the legacy classes

- `addItem` renames a label that exists: the second `row` becomes `row__dup_1`.
- `==` between two Bags also compares the labels.
- A label cannot contain `?`.
- Formulas and validators of a Bag are not available.
- These Python names are not available: `copy`, `asDictDeeply`, `fromYaml`, `has_key`,
  `iteritems`, `iterkeys`, `itervalues`, `getDeepestNode`, `nodesByAttr`, `rootattributes`,
  `setCallBackItem`, `EnvResolver`, `UidResolver`, `TsResolver`, `TxtDocResolver`.

These differences are also active with all the switches off:

- The JavaScript `sort` reads only the first letter of the direction.
  `a` and `d` ignore the case. `A` and `D` do not.
- The JavaScript resolver has `expired` as a property, not as a method.
- The JavaScript Bag and resolver classes are ES classes. `dojo.declare` cannot extend them.
- A wrong RPC answer publishes `client_error` with the type `bag_parse`, not `xml_parse`.
