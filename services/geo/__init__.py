"""Map data on hand: place names, boundaries, heights and the compass.

Everything here reads files kept in one folder (``store.root()``, by default
``/data/geodata``) and answers offline, with no model:

``store``      where the files are, what is installed, what each set is for
``magnetic``   magnetic declination from the World Magnetic Model
``elevation``  the height of the ground at a point, a profile, line of sight
``names``      every named place and feature (GeoNames), postcodes, what is nearby
``regions``    which US state and county a point is in
``here``       all of the above for one point

The assistant reaches it through the ``geo_lookup`` tool, the screen and other
programs through ``/api/geo/*`` and ``scripts/aegis-geo``. See ``docs/geo.md``.
"""
