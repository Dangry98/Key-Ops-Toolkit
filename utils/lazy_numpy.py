"""numpy, imported the first time a Key Ops tool uses it instead of while the add-on starts.

Importing numpy takes about a quarter of a second, and most sessions never run a tool that needs it.
Use it like the real module: `from ..utils.lazy_numpy import np`, then `np.array(...)` as usual.
Each name is looked up once and then kept on the stand-in, so later uses cost the same as plain numpy.
"""


class _LazyNumpy:
    def __getattr__(self, name):
        import numpy
        value = getattr(numpy, name)
        setattr(self, name, value)
        return value

    def __repr__(self):
        return "<numpy, imported on first use>"


np = _LazyNumpy()
