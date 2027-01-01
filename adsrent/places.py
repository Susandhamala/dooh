"""The kinds of place a board can stand in, each with a real photo and where its board is in that photo."""

# corners: top left, top right, bottom right, bottom left, as parts of the photo's width and height
SETTINGS = {
    "street": {"label": "Busy street, on a wall", "kind": "digital", "ratio": 1.6,
               "corners": [[.1675, .105], [.4637, .2483], [.4637, .5133], [.1675, .4383]],
               "credit": ("Street in Kathmandu", "Jorge Lascar", "BY", "https://www.flickr.com/photos/8721758@N06/17209324994")},
    "rooftop": {"label": "On a rooftop", "kind": "digital", "ratio": .69,
                "corners": [[.138, .1136], [.4038, .1136], [.4038, .6442], [.1292, .6187]],
                "credit": ("Advertising; Giant billboards on the tops of buildings", "Wonderlane", "BY", "https://www.flickr.com/photos/71401718@N00/3931659387")},
    "cafe": {"label": "TV in a café or shop", "kind": "digital", "ratio": 1.6,
             "corners": [[.2055, .2915], [.5904, .3401], [.5845, .6608], [.2055, .655]],
             "credit": ("Decor - Oasis Bakery", "avlxyz", "BY-SA", "https://www.flickr.com/photos/10559879@N00/4631395147")},
    "shelter": {"label": "Bus stop", "kind": "digital", "ratio": .66,
                "corners": [[.3018, .0924], [.7471, .0964], [.7305, .9349], [.3203, .9297]],
                "credit": ("A Short Sharp Read", "Chris Bloom", "BY-SA", "https://www.flickr.com/photos/51048785@N00/3517189411")},
    "hoarding": {"label": "Roadside hoarding", "kind": "print", "ratio": 3.45,
                 "corners": [[.085, .3672], [.8906, .4128], [.8906, .7083], [.085, .694]],
                 "credit": ("Ooh - A Blank Billboard!", "mikecogh", "BY-SA", "https://www.flickr.com/photos/89165847@N00/51796450518")},
    "highway": {"label": "Highway", "kind": "print", "ratio": 2.5,
                "corners": [[.2606, .2929], [.7636, .3495], [.7636, .6121], [.2606, .596]],
                "credit": ("Minnetonka Feed Store and Bar", "el-toro", "BY", "https://www.flickr.com/photos/7377398@N02/15040565829")},
    "pole": {"label": "High on a pole", "kind": "print", "ratio": 3.6,
             "corners": [[.2354, .3325], [.8241, .2802], [.8291, .4962], [.238, .5266]],
             "credit": ("Blank Billboard", "bjornmeansbear", "BY-SA", "https://www.flickr.com/photos/64519085@N00/4495318473")},
}
DEFAULT = {"digital": "street", "print": "hoarding"}


def setting(board) -> dict:
    """The setting of a board, or of an ad that carries its board's setting and kind."""
    key = board["setting"] if board["setting"] in SETTINGS else DEFAULT[board["kind"]]
    return {"key": key, **SETTINGS[key]}
