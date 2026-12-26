# Sandal
A command-line Landsat (OLI) pansharpener 🩴

_As of 2026-12-24, Sandal is in early beta. Basic functionality and constants may change. Report problems or make thoughtful suggestions by opening an issue._

Sandal visualizes imagery from OLI and OLI2, twin photographic sensors on the Landsat 8 and 9 satellites. The data is [free from USGS](https://earthexplorer.usgs.gov/) and cost-of-serving from [various commercial repositories](https://registry.opendata.aws/usgs-landsat/). If you just want to try it, [skip to installation](https://github.com/celoyd/sandal#installation).

Specifically, Sandal:

1. Combines the visible 30 m bands, with special attention to color reproduction.
2. Sharpens them to 15 m using the panchromatic band and a sensible pansharpening method.
3. Applies a simple, tunable color curve for contrast and to avoid clipping things brighter than a Lambertian reflector (e.g., some clouds and sun-facing, snow-covered cirques).
4. Produces a geoTIFF that can be used with standard geospatial tools (the GDAL ecosystem, QGIS, and so on), or as an ordinary TIFF in ordinary image editors.
5. Does all this concurrently.

In sum, it processes a Landsat bundle – the download package for a single scene – into a convenient form for visualization. It does _not_ attempt to apply scene-specific color corrections, atmospheric correction, illumination correction, or other processing; nor does it consider data outside the visible range. Its scope is only turning radiances into colors. (More technically, it works on L1B inputs.) Conceptually, Sandal is a descendant of [Potato](https://github.com/celoyd/potato/), a more elaborate pansharpener for WorldView-2/3 reflectance data.

For installation and quickstart instructions, please see [the bottom of this document](https://github.com/celoyd/sandal#installation).

## Attitude

There are many worthy goals for something like Sandal: quality of output, readability of code, ease of use, and so on. Each of these goals has its own sub-goals and points of controversy. Sandal aims for balance. It’s not the very fastest pansharpener, for example, but it is _moderately_ optimized. Making it much faster would start to add dependencies, rely on GPU hardware, require non-obvious code tricks, and so on. So it’s fast-ish but certainly not as fast as theoretically possible. And as for speed, so for quality of output, &c.

Sandal is not a reference implementation, with logging, tests, formal verification, complete type hints, full modularity, and so on. However, it’s written with the idea that people might look at how it does things and pull bits they find useful. Thus the relatively permissive license.

## Pansharpening

Sandal uses a simple high-pass method. We convert multispectral bands to a color image (see below) and high-pass the panchromatic band. The high-pass is multiplicative: it’s (full-res pan band)/(low-res pan band). Then we upsample the low-resolution color image and multiply the high-pass into its [oklab L](https://en.wikipedia.org/wiki/Oklab_color_space).

This is much less elaborate than many pansharpening methods, but is very effective for OLI, which is comparatively easy to pansharpen. This is because of (1) OLI’s good spectral coverage and (2) its small spatial resolution gap. Even very crude upsampling would be equivalent to [4:2:0 chroma subsampling](https://en.wikipedia.org/wiki/Chroma_subsampling), which is not that bad on the scale of things. There are better and worse ways to do OLI pansharpening, but the floor is pretty high for any halfway sensible method. Sandal is not trying to make any big points in this area.

## Color

The one place where Sandal tries to do something unusual is in its “camera color matrix” – the way that energy from input sensor bands is distributed across output visible colors. Most Landsat processing that I have seen (and done) takes what we can call the _nominal_ approach: it puts the OLI red band’s data in the sRGB red channel, green in green, and blue in blue. This is approximately correct, and leads to few severe color distortions. We could sketch this method as a band loading:

### Nominal OLI → sRGB color matrix

|        | OLI coastal | OLI blue | OLI green | OLI red |
| ------ | ----------: | -------: | --------: | ------: |
| sRGB R |       0.00  |    0.00  |     0.00  |   1.00  |
| sRGB G |       0.00  |    0.00  |     1.00  |   0.00  |
| sRGB B |       0.00  |    1.00  |     0.00  |   0.00  |
| swatch | ![](https://placehold.co/40x20/000000/000000.png) | ![](https://placehold.co/40x20/0000ff/0000ff.png) | ![](https://placehold.co/40x20/00ff00/00ff00.png)  | ![](https://placehold.co/40x20/ff0000/ff0000.png) |

Sandal, however, uses a color matrix acquired by fitting OLI band responses and XYZ color-matching functions to [EMIT](https://earth.jpl.nasa.gov/emit/) hyperspectral data. (I have not properly written this up, although the approach is reasonably straightforward. I’m hoping the response to this project guides me on where to focus my documentation efforts and at what technical depth.)

This statistically better correspondence between sRGB channels and OLI bands is roughly:

### Fitted OLI → sRGB color matrix

|        | OLI coastal | OLI blue | OLI green | OLI red |
| ------ | ----------: | -------: | --------: | ------: |
| sRGB R |       0.20  |   -0.42  |     0.38  |   0.69  |
| sRGB G |      -0.15  |    0.31  |     0.62  |  -0.06  |
| sRGB B |       0.60  |    0.20  |    -0.08  |  -0.01  |
| swatch | ![](https://placehold.co/40x20/7b00ca/7b00ca.png) | ![](https://placehold.co/40x20/00967b/00967b.png) | ![](https://placehold.co/40x20/a4cd00/a4cd00.png) | ![](https://placehold.co/40x20/d70000/d70000.png) |

We are getting visible information from the coastal band, and the blue and green OLI bands are shifted off their same-name primaries: they’d be more precisely called the jade band and the chartreuse band. These primary swatches, however, can only be loose suggestions. The actually implied colors are not displayable on standard monitors, because we don’t have a negative sRGB green primary to illuminate to make the coastal band’s color, for example. We have to sort of stare at it and imagine a violeter violet.

Another way of saying this is that the OLI bands give us a color gamut that does not fit in the sRGB gamut. In fact the sRGB gamut doesn’t fit inside _it_ either; for example, our CCM here can never, given any real input spectrum, produce pure sRGB green (#00ff00). While this is not theoretically ideal, the argument in Sandal is that it’s roughly ideal _given the real sensor_, lacking a magic hyperspectral sensor that does everything. (Sandal also provides for output into the larger-gamut [Display P3](https://en.wikipedia.org/wiki/DCI-P3) space.)

### Examples

We can also come at this problem via false color. If you’ve used [EarthExplorer](https://earthexplorer.usgs.gov/) to search for Landsat bundles much, you’ll have seen the [“veggie” band combination](https://www.usgs.gov/media/images/common-landsat-band-combinations). This puts shortwave infrared in the red band, near infrared in green band, and red in blue. That’s sRGB R,G,B = OLI 6,5,4: you can imagine an extended version of the matrices above with 1s where sRGB G intersects OLI near-infrared, and so on. It looks like this (Mekong delta, LC09_L1TP_125053_20250228_20250228_02_T1):

![OLI 6,5,4 of the Mekong Delta](docs/images/Mekong-veggie.jpeg)

This is good for browsing purposes because it highlights vegetation, contrasts land against water, and cuts through haze. If you want to know _in general terms_ what’s in a Landsat image without image-specific adjustments, this is very effective. It’s also kind of true-ish color in that things are light or dark roughly in proportion to what we would see, vegetation is green, soil is typically in the red/gray/brown triangle, and so on.

It’s not, however, actually true color. If you ask for true color, what you’ll usually get is the nominal mix from above (4,3,2):

![OLI 4,3,2 of the Mekong Delta](docs/images/Mekong-nominal.jpeg)

This is less clear in a clinical sense, but far more realistic. We’re getting something closer to the actual color of vegetation, and the water is showing up in colors it wouldn’t be surprising to see in real river water.

Sandal’s color matrix, then, goes a little further, and is incrementally more accurate:

![OLI fitted color of the Mekong Delta](docs/images/Mekong-sandal.jpeg)

Now we still have greens, but with less glow to them, and the atmosphere itself is more obvious. This is a better match for [images from space](https://eol.jsc.nasa.gov/Collections/EarthFromSpace/printinfo.pl?PHOTO=STS075-721-47). It’s what the Mekong delta looks like in the dry season: [bits of green, lots of brown, and significant haze](https://www.youtube.com/watch?v=HueYlMFM2xo). With a little work, we can figure out what’s going on in the nominal version: for example, the “green” band that’s actually yellow-green was mapping some yellow or yellow-green senescent or semi-senescent vegetation to the green primary. It’s also cutting through haze by ignoring the coastal blue band, which lends clarity but has to be paid back in accuracy.

If you look at photos astronauts take with high-end film and digital cameras, and listen to their descriptions, Earth in general is not bright green from space. Like spring hills seen from a long distance, and for the same reasons, rich greens end up muted and subtle. But the information is still there, and processing the image to account for the haze can bring the greens back, closer to the colors we see on the ground. The goal with Sandal is to show something like what you’d see from space: but also, connected to that, to give something that’s a more accurate starting point for adjustment.

### A landscape photo analogy

If this is having trouble sticking, it’s not your fault. These are tricky concepts that most people have no reason ever to think about. One last approach that might help: notice that the OLI bands are offset toward longer wavelengths than the sRGB primaries. This basically rotates them in hue space, around the color wheel.

For example, here’s a photo entitled [_Highway approaching the Snake River near Perry, Washington, in what's called the Palouse, a geographic region encompassing parts of southeastern Washington, and parts of neighboring Oregon and Idaho_](https://www.loc.gov/pictures/collection/highsm/item/2018699078/) (from the Library of Congress’s wonderful [Carol M. Highsmith](https://en.wikipedia.org/wiki/Carol_M._Highsmith) collection):

![An image of a landscape](docs/images/Palouse-shifted.jpeg)

This probably looks like a reasonable image. And it is: there’s nothing severely wrong with it. Some brands of color film, for example, might produce a photo just like this. But its colors are slightly rotated in a hue space, moving a small amount of what was really yellow into the green channel and so on. The original looks like this:

![A slightly nicer image of a landscape](docs/images/Palouse.jpeg)

On comparison, the second one is preferable. It’s more accurate. It’s less green, which for many people makes a landscape less appealing, but it’s green where it should be. And these correct color angles are what Sandal is bringing to Landsat OLI.

## Installation

There are many ways to install python packages, ha ha. This is my process to make an editable installation on Ubuntu 26. Other ways may also work.

First, get the code:

```sh
git clone https://github.com/celoyd/sandal.git
cd sandal
```

Make and enter a virtual environment:

```sh
python3 -m venv .venv
source .venv/bin/activate
```

Install sandal and its dependencies:

```sh
python3 -m pip install -e .
```

Now you should have a `sandal` command in this shell session. Now that it’s installed, in a new session, you will only have to do the `source .venv/bin/activate` part to get it back.

There are various issues that could come up with python versions, &c, that would not be specific to this package and that I would not the the best person to help with. If you see a way I could make the installation more reliable, however, let me know.

## Quickstart

Get some data. Sandal is only designed to work on Landsat 8 and 9 Collection 2 Level 1B data. From the caps you can tell these are defined terms, but this is the main processing level out there. Two possible ways to get it are:

### Option 1: Landsat data from EarthExplorer

Go to [EarthExplorer](https://earthexplorer.usgs.gov/) and sign in (creating an EarthData account if you don’t already have one: it’s free fun).

On the map, drop a pin somewhere.

In the tabs on the left, go to Data Sets. Expand Landsat. Within, expand Landsat Collection 2 Level-1. Select Landsat 8-9 OLI/TIRS C2 L1, like so:

![Screenshot](docs/images/c2l1.png)

Click Results and wait a moment for them to populate. Now on the left you’ll have a lot of little preview images. Find one you like and click Download Options, the one with the green arrow, thus:

![Screenshot](docs/images/download-options.png)

Click Download All Files Now. This will be roughly 1 gigabyte or somewhat more. (You could in theory filter out the non-visible bands but that adds some potentially confusing steps, so let’s just waste a bit of transfer volume.)

Now you have a .tar file which you can expand into a _bundle_, a folder containing many .TIF files and some metadata. Skip to “Applying Sandal” below.

### Option 2: Landsat data from AWS

If you have an AWS account, it’s convenient to use [the open data repository](https://registry.opendata.aws/usgs-landsat/). (I gather other cloud companies have equivalents.) It’s requester-pays, meaning you incur some transfer cost once you’re past the free threshold, but for typical bundle sizes it should be about 3¢ a pop. I have this shell alias in my `.zshrc`:

```sh
c2o () {
	scene=$1 
	year=`echo $scene | cut -c 18-21` 
	pth=`echo $scene | cut -c 11-13` 
	row=`echo $scene | cut -c 14-16` 
	prefix='s3://usgs-landsat/collection02/level-1/standard/oli-tirs' 
	echo $prefix
	mkdir -p $scene
	aws s3 sync "$prefix/$year/$pth/$row/$scene/" $scene --request-payer requester
}
```

A workflow I often use is to browse on EarthExplorer, then use this to actually get the data. You could also, say, filter the [bulk metadata](https://www.usgs.gov/landsat-missions/bulk-metadata-service) to find the things you need programmatically.

### Applying Sandal

If your bundle’s path is, say, `~/Downloads/LC08_L1TP_159073_20261222_20261222_02_RT`, do this:

```
sandal ~/Downloads/LC08_L1TP_159073_20261222_20261222_02_RT test.tiff
```

This should run for roughly a minute, less if you have a fast computer, and give you a ~250 megapixel image at `test.tiff`.

Refer to `sandal --help` for various parameters to adjust concurrency, output brightness, and so on. From now on, that’s your primary documentation. Have fun out there.
