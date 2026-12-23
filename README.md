# Sandal
A Landsat (OLI) pansharpener 🩴

Sandal visualizes Landsat satellite imagery, which is [free from USGS](https://earthexplorer.usgs.gov/) and cost-of-serving from [various commercial repositories](https://registry.opendata.aws/usgs-landsat/).

Specifically, it:

1. Combines all the visible bands, with special attention to color reproduction.
2. Applies a simple, customizable color curve for contrast and to avoid clipping things brighter than a theoretical Lambertial reflector (e.g., some clouds and sun-facing, snow-covered cirques).
3. Produces a geoTIFF that can be used with standard geospatial tools (the GDAL ecosystem, QGIS, and so on).

## Attitude

There are many worthy goals for something like Sandal: quality of output, readability of code, ease of use, and so on. Each of these goals has its own sub-goals and points of controversy. Sandal aims for balance. It’s not the very fastest pansharpener, for example, but it is _moderately_ optimized. Making it much faster would start to add dependencies, rely on GPU hardware, require non-obvious code tricks, and so on. So it’s fast-ish but certainly not as fast as theoretically possible. And as for speed, so for quality of output, _et cetera_.

## Color

The one place where Sandal tries to do something unusual is in its “camera color matrix” – the way the image bands are allocated to visible colors. Most Landsat processing that I have seen (and done) takes what we can call the _nominal_ approach: it puts the OLI red band’s data in the sRGB red channel, green in green, and blue in blue. This is approximately correct, and leads to few severe color distortions. We could sketch this as band loading like this:

### Nominal OLI → sRGB color matrix

|        | OLI coastal | OLI blue | OLI green | OLI red |
| ------ | ----------: | -------: | --------: | ------: |
| sRGB R |       0.00  |    0.00  |     0.00  |   1.00  |
| sRGB G |       0.00  |    0.00  |     1.00  |   0.00  |
| sRGB B |       0.00  |    1.00  |     0.00  |   0.00  |
| swatch | ![](https://placehold.co/40x20/000000/000000.png) | ![](https://placehold.co/40x20/0000ff/0000ff.png) | ![](https://placehold.co/40x20/00ff00/00ff00.png)  | ![](https://placehold.co/40x20/ff0000/ff0000.png) |

Sandal, however, uses a color matrix acquired by fitting OLI band responses and XYZ color-matching functions to EMIT hyperspectral data. (I have not properly documented this, although the approach is reasonably staightforward. I’m hoping the response to this project guides me on where to focus my documentation efforts and at what technical depth.)

A statistically better correspondence between sRGB channels and OLI bands is:

### Fitted OLI → sRGB color matrix

|        | OLI coastal | OLI blue | OLI green | OLI red |
| ------ | ----------: | -------: | --------: | ------: |
| sRGB R |       0.20  |   -0.42  |     0.38  |   0.69  |
| sRGB G |      -0.15  |    0.31  |     0.62  |  -0.06  |
| sRGB B |       0.60  |    0.20  |    -0.08  |  -0.01  |
| swatch | ![](https://placehold.co/40x20/7b00ca/7b00ca.png) | ![](https://placehold.co/40x20/00967b/00967b.png) | ![](https://placehold.co/40x20/a4cd00/a4cd00.png)  | ![](https://placehold.co/40x20/d70000/d70000.png) |

We are getting visible information from the coastal band, and the blue and green OLI bands are shifted off their same-name primaries: they’d be more precisely called the jade band and the chartreuse band. These primary swatches, however, are only loose suggestions. They are actually not displayable on standard monitors, because we don’t have a negative sRGB green primary to illuminate to make the coastal band’s color, for example; we have to sort of stare at it and imagine more violet.

Another way of saying this is that the OLI bands give us a color gamut that does not fit in the sRGB gamut. In fact the sRGB gamut doesn’t fit inside it either; for example, our CCM here can never, given any real input spectrum, produce pure sRGB green (#00ff00). While this is not theoretically ideal, the argument in Sandal is that it’s roughly ideal _given the real sensor_ and not a magical hyperspectral sensor that does everything.

Another way to think about this is via false color. If you’ve used [EarthExplorer](https://earthexplorer.usgs.gov/) to search for Landsat bundles much, you’ll have seen the [“veggie” band combination](https://www.usgs.gov/media/images/common-landsat-band-combinations). This puts shortwave infrared in the red band, near infrared in green band, and red in blue. That’s sRGB R,G,B = OLI 6,5,4: you can imagine an extended version of the matrices above with 1s where sRGB G intersects OLI near infrared, and so on. It looks like this (Mekong delta, LC09_L1TP_125053_20250228_20250228_02_T1):

![OLI 6,5,4 of the Mekong Delta](docs/images/Mekong-veggie.jpeg)

This is good for browsing purposes because it strongly highlights vegetation, creates contrast against water, and cuts through haze. If you want to know _in general terms_ what’s in a Landsat image without image-specific adjustments, this is very effective. It’s also sorta-kinda true color in that things are light or dark roughly in proportion to what we would see, vegetation is green, soil is typically in the red/gray/brown triangle, and so on.

It’s not, however, actually true color. If you ask for true color, what you’ll usually get is the nominal mix from above (4,3,2):

![OLI 4,3,2 of the Mekong Delta](docs/images/Mekong-nominal.jpeg)

This is less clear in a clinical sense, but far more realistic. We’re getting something closer to the actual color of the vegetation, and the water is showing up in colors it wouldn’t be surprising to see in real river water.

Sandal’s color matrix, then, goes a little further:

![OLI fitted color of the Mekong Delta](docs/images/Mekong-sandal.jpeg)

Now we’ve lost almost any pop from the greens, and the blue-to-violet tropical haze is obvious. But this is, in fact, a better match for [images from space](https://eol.jsc.nasa.gov/Collections/EarthFromSpace/printinfo.pl?PHOTO=STS075-721-47).