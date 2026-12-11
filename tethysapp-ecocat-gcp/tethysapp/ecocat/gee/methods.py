import ee
import pandas as pd
import shapely
from datetime import datetime as dt
from geojson import Point, Polygon, MultiPolygon, Feature, FeatureCollection
from ee.ee_exception import EEException
from pygbif import occurrences as occ
from pygbif import species
from statsmodels.stats.outliers_influence import variance_inflation_factor
from typing import Optional, Tuple
from . import params as gee_account
from .gee_functions import *
from ..helpers import *
from ..model import *

if gee_account.service_account:
    try:
        credentials = ee.ServiceAccountCredentials(gee_account.service_account, gee_account.private_key)
        ee.Initialize(credentials)
    except EEException as e:
        print(str(e))
else:
    try:
        ee.Initialize()
    except EEException as e:
        print('Unable to initialize GEE. If installing ignore this warning.')

def get_taxon_key(name: str, rank: Optional[str] = None) -> Tuple[Optional[str], str, float]:
    """
    Retrieve the GBIF taxon key for a classification at a certain rank
    """

    # Look up names in all taxonomies in GBIF
    if rank:
        query = species.name_backbone(scientificName=name, taxonRank=rank)
    else:
        query = species.name_backbone(scientificName=name)

    # Check that a match was found
    conf = float(query['diagnostics']['confidence'])
    if query['diagnostics']['matchType'] != 'NONE':
        taxon_key = query['usage']['key']
        taxon_name = query['usage']['name']
        return taxon_key, taxon_name, conf
    else:
        return None, 'No match found', conf

def get_gbif_occurrences(user_dict: dict, year: str, taxonKey: str, basis: Optional[str] = None) -> FeatureCollection:
    """
    Get all occurrences of a classification within the RoI during the assessment period.
    """

    # Get the user inputs
    roi_geoms = user_dict['roi']
    year = int(year)

    # Convert the RoI from a FeatureCollection to a single geometry (Polygon or MultiPolygon)
    coords = [i['geometry']['coordinates'] for i in roi_geoms['features']]
    if len(coords) == 1:
        roi_geom = Polygon(coords[0])
    else:
        roi_geom = MultiPolygon(coords)

    # Convert geometry from GeoJSON to Well Known Text (WKT)
    roi_wkt = shapely.geometry.shape(roi_geom)

    # Get the bounds of the RoI
    roi_bounds_wkt = shapely.geometry.box(*(roi_wkt.bounds), ccw=True)

    # Get all occurrences within the bounds of the RoI
    if basis:
        query = occ.search(taxonKey=taxonKey, 
                        basisOfRecord=basis,
                        geometry=roi_bounds_wkt, 
                        hasGeospatialIssue=False, 
                        hasCoordinate=True, 
                        # year=(year - 1, year + 1), 
                        limit=1000)
    else:
        query = occ.search(taxonKey=taxonKey,
                        geometry=roi_bounds_wkt, 
                        hasGeospatialIssue=False, 
                        hasCoordinate=True, 
                        # year=(year - 1, year + 1), 
                        limit=1000)

    # Extract the coordinates and properties of each occurrence
    cols = ['taxonKey', 'scientificName', 'decimalLatitude', 'decimalLongitude', 'coordinateUncertaintyInMeters', 'eventDate', 'occurrenceStatus', 'basisOfRecord', 'institutionCode', 'license']
    occurrences = [{k: v for k, v in result.items() if k in cols} for result in query['results']]

    # Convert the occurrences to a GeoJSON and filter the occurrences for just those inside the RoI
    occ_features = [Feature(geometry=Point((occ['decimalLongitude'], occ['decimalLatitude'])), properties={k: v for k, v in occ.items() if k not in ['decimalLatitude', 'decimalLongitude']}) for occ in occurrences if roi_wkt.contains(shapely.Point(occ['decimalLongitude'], occ['decimalLatitude']))]

    # Remove occurrences with poor coordinate uncertainty and non-commercial licenses
    occ_features = [feature for feature in occ_features if feature['properties'].get('coordinateUncertaintyInMeters', None) is not None]
    occ_features = [feature for feature in occ_features if feature['properties']['coordinateUncertaintyInMeters'] <= 100]
    occ_features = [feature for feature in occ_features if feature['properties']['license'] != "http://creativecommons.org/licenses/by-nc/4.0/legalcode"]

    return FeatureCollection(occ_features)

def image_to_map_id(image_name: str, vis_params: ee.Dictionary) -> str:
    """
    Get map_id parameters.
    """

    # Make sure the input is a GEE image
    ee_image = ee.Image(image_name)

    # Get the map ID for the image with the given visualisation parameters
    map_id = ee_image.getMapId(vis_params)

    # Return the tile URL
    tile_url = map_id['tile_fetcher'].url_format

    return tile_url

def get_image_url(roi: dict, year: str, layer: str, scale: int, reduce: int, window: Optional[int] = None, min_val: Optional[str] = None, max_val: Optional[str] = None, ecosystem: Optional[dict] = None, background: Optional[dict] = None, tile_scale: int = 1, max_window: int = 5) -> Tuple[str, str, str, Optional[str]]:
    """
    Get a URL for a GEE image asset.
    """

    # Initialise the warning shown to the user if a non-zero window is used
    warning = None

    # Convert the list of geometries to a FeatureCollection and get the bounding box
    roi_collection = ee.FeatureCollection(roi)
    roi_geom = roi_collection.geometry().bounds()

    # Initialise the visualisation parameters
    vis_params = {}

    # Get the start and end date to use for filtering
    start_date = ee.Date.fromYMD(int(year), 1, 1)
    end_date = ee.Date.fromYMD(1 + int(year), 1, 1)

    # MODIS Leaf Area Index
    if layer == 'lai':
        collection = ee.ImageCollection('MODIS/061/MCD15A3H').filterBounds(roi_geom).filterDate(start_date, end_date)
        if collection.size().getInfo() == 0:
            raise EEException("No LAI data is available for this Region of Interest. Please use a different RoI")
        image = collection.select('Lai').median()
        vis_params['palette'] = ['red', 'white', 'green']

    # MODIS Net Primary Productivity
    elif layer == 'npp':
        npp_terra_collection = ee.ImageCollection('MODIS/061/MOD17A3HGF').filterBounds(roi_geom).filterDate(start_date, end_date)
        npp_aqua_collection = ee.ImageCollection('MODIS/061/MYD17A3HGF').filterBounds(roi_geom).filterDate(start_date, end_date)
        collection = npp_terra_collection.merge(npp_aqua_collection)
        if collection.size().getInfo() == 0:
            raise EEException("No NPP data is available for this Region of Interest. Please use a different RoI")
        image = collection.select('Npp').median()
        vis_params['palette'] = ['red', 'white', 'green']

    # Elevation
    elif layer == 'dem':
        collection = ee.ImageCollection('projects/sat-io/open-datasets/FABDEM').filterBounds(roi_geom)
        if collection.size().getInfo() == 0:
            raise ValueError("No DEM data is available for this Region of Interest (RoI). Please use a different RoI")
        image = collection.mosaic().setDefaultProjection('EPSG:3857', None, 30)

    # Slope
    elif layer == 'slope':
        collection = ee.ImageCollection('projects/sat-io/open-datasets/FABDEM').filterBounds(roi_geom)
        if collection.size().getInfo() == 0:
            raise ValueError("No DEM data is available for this Region of Interest (RoI). Please use a different RoI")
        image = ee.Terrain.slope(collection.mosaic().setDefaultProjection('EPSG:3857', None, 30))
        vis_params['palette'] = ['red', 'white', 'green']

    # Global Canopy Height Model for 2019
    elif layer == 'chm':
        collection = ee.ImageCollection('projects/sat-io/open-datasets/GLAD/GEDI_V27').filterBounds(roi_geom)
        if collection.size().getInfo() == 0:
            raise EEException("No canopy height data is available for this Region of Interest. Please use a different RoI")
        image = collection.mosaic()
        vis_params['palette'] = ['red', 'white', 'green']

    # Hansen Forest Loss since 2000
    elif layer == 'hansen':
        image = ee.Image('UMD/hansen/global_forest_change_2025_v1_13').select('lossyear').add(2000)
        min_val, max_val = 2001, int(year)
        vis_params['palette'] = ['yellow', 'red']

    # Google DeepMind Forest Typology V2 Beta
    elif layer == 'forty':
        try:
            collection = ee.ImageCollection(f'projects/nature-trace/assets/forest_typology/v2_beta/{year}').filterBounds(roi_geom)
        except:
            raise EEException("Could not access Forest Typology data for this year")
        if collection.size().getInfo() == 0:
            raise EEException("No Forest Typology data is available for this Region of Interest. Please use a different RoI")
        image = collection.mosaic().toArray().arrayArgmax().arrayGet([0]).add(1)
        image = image.updateMask(image.neq(6))
        image = image.where(image.eq(7), 1)
        min_val, max_val = 1, 5
        vis_params['palette'] = ['#1B7837', '#7FBF7B', '#1D91C0', '#E65FA9']

    # Global Mangrove Watch
    elif layer == 'gmw':
        collection = ee.ImageCollection("projects/earthengine-legacy/assets/projects/sat-io/open-datasets/GMW/extent/GMW_V3").filterBounds(roi_geom).filterDate(start_date, end_date)
        if collection.size().getInfo() == 0:
            raise EEException("No Global Mangrove Watch data is available for this Region of Interest. Please use a different RoI")
        image = collection.select('b1').median().selfMask()
        min_val, max_val = 0, 1
        vis_params['palette'] = ['#00c5bd']

    # RESOLVE Ecoregions
    elif layer == 'ecoregions':
        collection = ee.FeatureCollection('RESOLVE/ECOREGIONS/2017').filterBounds(roi_geom)
        if collection.size().getInfo() == 0:
            raise EEException("No Ecoregions data is available for this Region of Interest. Please use a different RoI")
        color_updates = [{'ECO_ID': 204, 'COLOR': '#B3493B'}, {'ECO_ID': 245, 'COLOR': '#267400'}, {'ECO_ID': 259, 'COLOR': '#004600'}, {'ECO_ID': 286, 'COLOR': '#82F178'}, {'ECO_ID': 316, 'COLOR': '#E600AA'}, {'ECO_ID': 453, 'COLOR': '#5AA500'}, {'ECO_ID': 317, 'COLOR': '#FDA87F'}, {'ECO_ID': 763, 'COLOR': '#A93800'}]
        collection = collection.map(lambda feat: feat.set({'style': {'color': feat.get('COLOR'), 'width': 0}}))
        for i in range(len(color_updates)):
            color_updates[i]['layer'] = collection.filterMetadata('ECO_ID', 'equals', color_updates[i]['ECO_ID']).map(lambda f: f.set({'style': {'color': color_updates[i]['COLOR'], 'width': 0}}))
            collection = collection.filterMetadata('ECO_ID', 'not_equals', color_updates[i]['ECO_ID']).merge(color_updates[i]['layer'])
        image = collection.style(styleProperty='style')
        min_val, max_val = 0, 255

    # World Database of Protected Areas
    elif layer == 'wdpa':
        collection = ee.FeatureCollection('WCMC/WDPA/current/polygons').filterBounds(roi_geom).filter(ee.Filter.eq('REALM', 'Terrestrial')).filter(ee.Filter.gte('REP_AREA', 100)).sort('REP_AREA', ascending=False)
        if collection.size().getInfo() == 0:
            raise EEException("No terrestrial WDPA data is available for this Region of Interest. Please use a different RoI")
        image = ee.Image().float().paint(collection, 'REP_AREA').randomVisualizer()
        min_val, max_val = 0, 255

    # If a optical image (visible or index) is selected
    else:

        # If the assessment window has not been checked yet
        if window is None:

            # Check an assessment window from 0 to 5 years
            for window in range(0, max_window + 1):

                start_year = int(year) - window if int(year) - window >= 1982 else 1982
                end_year = int(year) + window if int(year) + window <= 2025 else 2025

                # Find all valid Sentinel-2 images covering the RoI if 2017 or later
                if int(year) >= 2017 and int(year) <= 2025:
                    collection = get_sentinel_collection(year=year, window=window, roi_geom=roi_geom)

                # Find all valid Landsat 4-8 images covering the RoI if between 1982 and 2017
                elif int(year) >= 1982 and int(year) < 2017:
                    collection = get_landsat_collection(year=year, window=window, roi_geom=roi_geom)

                else:
                    raise ValueError(f"Invalid year. Got {year}")

                # If no images were found for this year, skip
                if collection.size().getInfo() == 0:
                    continue

                # Find the first quartile (Q1) of the observation counts per pixel across the RoI
                Q1_count = collection.select('R').count().reduceRegion(geometry=roi_geom, reducer=ee.Reducer.percentile([25]), maxPixels=1e13, scale=10*scale, tileScale=tile_scale).get('R').getInfo()
                
                # Check that the count was correctly calculated
                if Q1_count is None:
                    raise EEException("Number of observations per pixel in the RoI could not be checked")

                # If there are sufficient observations per pixel, break the loop
                if Q1_count >= 10:

                    # Warn the user of when their assessment starts and end
                    if window != 0:
                        start_year = int(year) - window if int(year) - window >= 1982 else 1982
                        end_year = int(year) + window if int(year) + window <= 2025 else 2025
                        if int(year) < 2017:
                            warning = f"To ensure that there is sufficient data, assessment will occur between {start_year} and {end_year} inclusive-inclusive"
                        else:
                            warning = f"To preserve quality, the image shown on screen will include data from {start_year} to {end_year} inclusive-inclusive"
                    break

                # Otherwise, if the window optimisation failed, raise an error
                elif window == max_window:
                    raise ValueError(f"Insufficient data could be found for this RoI between {start_year} and {end_year} (inclusive-inclusive). Please use a different RoI or a larger resolution")

        else:

            # Find all valid Sentinel-2 images covering the RoI if 2017 or later
            if int(year) >= 2017 and int(year) <= 2025:
                collection = get_sentinel_collection(year=year, window=window, roi_geom=roi_geom)

            # Find all valid Landsat 4-8 images covering the RoI if between 1982 and 2017
            elif int(year) >= 1982 and int(year) < 2017:
                collection = get_landsat_collection(year=year, window=window, roi_geom=roi_geom)

            else:
                raise ValueError(f"Invalid year. Got {year}")
        
        # Median of visible bands
        if layer == 'visible':
            image = collection.median()
            vis_params['bands'] = ['R', 'G', 'B']

        # Number of observations per pixel
        elif layer == 'count':
            image = collection.select('R').count()
            vis_params['palette'] = ['red', 'white', 'green']

        # Normalised Difference Vegetation Index (NDVI) - Median
        elif layer == 'ndvi':
            image = collection.map(lambda img: img.normalizedDifference(['NIR', 'R'])).median()
            vis_params['palette'] = ['red', 'white', 'green']

        # Normalised Difference Vegetation Index (NDVI) - Std. Dev.
        elif layer == 'ndvi-std':
            image = collection.map(lambda img: img.normalizedDifference(['NIR', 'R'])).reduce(ee.Reducer.stdDev())
            vis_params['palette'] = ['red', 'white', 'green']

        # Enhanced Vegetation Index (EVI) - Median
        elif layer == 'evi':
            image = collection.map(lambda img: calculate_evi(img)).median()
            vis_params['palette'] = ['red', 'white', 'green']

        # Enhanced Vegetation Index (EVI) - Std. Dev.
        elif layer == 'evi-std':
            image = collection.map(lambda img: calculate_evi(img)).reduce(ee.Reducer.stdDev())
            vis_params['palette'] = ['red', 'white', 'green']

        # Soil-Adjusted Vegetation Index (SAVI) - Median
        elif layer == 'savi':
            image = collection.map(lambda img: calculate_savi(img)).median()
            vis_params['palette'] = ['red', 'white', 'green']

        # Soil-Adjusted Vegetation Index (SAVI) - Std. Dev.
        elif layer == 'savi-std':
            image = collection.map(lambda img: calculate_savi(img)).reduce(ee.Reducer.stdDev())
            vis_params['palette'] = ['red', 'white', 'green']

        # # Normalised Difference Moisture Index (NDMI) - Median
        elif layer == 'ndmi':
            image = collection.map(lambda img: img.normalizedDifference(['NIR', 'SWIR1'])).median()
            vis_params['palette'] = ['red', 'white', 'green']

        # Normalised Difference Moisture Index (NDMI) - Std. Dev.
        elif layer == 'ndmi-std':
            image = collection.map(lambda img: img.normalizedDifference(['NIR', 'SWIR1'])).reduce(ee.Reducer.stdDev())
            vis_params['palette'] = ['red', 'white', 'green']

        # # Normalised Difference Greenness Index (NDGI) - Median
        elif layer == 'ndgi':
            image = collection.map(lambda img: calculate_ndgi(img)).median()
            vis_params['palette'] = ['red', 'white', 'green']

        # Normalised Difference Greenness Index (NDGI) - Std. Dev.
        elif layer == 'ndgi-std':
            image = collection.map(lambda img: calculate_ndgi(img)).reduce(ee.Reducer.stdDev())
            vis_params['palette'] = ['red', 'white', 'green']
        
        # # Normalised Difference Phenology Index (NDPI) - Median
        elif layer == 'ndpi':
            image = collection.map(lambda img: calculate_ndpi(img)).median()
            vis_params['palette'] = ['red', 'white', 'green']

        # Normalised Difference Phenology Index (NDPI) - Std. Dev.
        elif layer == 'ndpi-std':
            image = collection.map(lambda img: calculate_ndpi(img)).reduce(ee.Reducer.stdDev())
            vis_params['palette'] = ['red', 'white', 'green']

        # Normalised Difference Water Index (NDWI) - Median
        elif layer == 'ndwi':
            image = collection.map(lambda img: img.normalizedDifference(['G', 'SWIR1'])).median()
            vis_params['palette'] = ['red', 'white', 'green']

        # Normalised Difference Built-up Index (NDBI) - Median
        elif layer == 'ndbi':
            image = collection.map(lambda img: img.normalizedDifference(['SWIR1', 'NIR'])).median()
            vis_params['palette'] = ['red', 'white', 'green']

        # Dissimilarity Index
        elif layer == 'di':
            image = get_dissimilarity_index(year=year, roi_geom=roi_geom, collection=collection, ecosystem=ecosystem, background=background, scale=scale, reduce=reduce, tile_scale=tile_scale)
            min_val, max_val = 0, 1
            vis_params['palette'] = ['green', 'white', 'red']

    # Clip the image to the RoI
    image = image.clipToCollection(roi_collection)

    # Reproject the image if the scale is large
    if scale > 100:
        image = image.reproject(crs='EPSG:4326', scale=scale)
    
    # If the user has provided min/max values
    if (min_val is not None and max_val is not None) and (min_val != '' and max_val != ''):
        if layer == 'dem':
            image = image.visualize(min=float(min_val), max=float(max_val), palette=['blue', 'green', 'yellow', 'brown', 'white']).divide(255).multiply(ee.Terrain.hillshade(image).divide(255))
            vis_params['min'], vis_params['max'] = 0.0, 1.0
        else:
            vis_params['min'], vis_params['max'] = float(min_val), float(max_val)
        min_str, max_str = f"Current min: {float(min_val):0.2f}", f"Current max: {float(max_val):0.2f}"

    # Show some layers with specific min/max unless specified
    elif layer == 'visible':
        if int(year) >= 1983:
            vis_params['min'], vis_params['max'] = 0.0, 0.3
            min_str, max_str = f"Current min: 0.00", f"Current max: 0.30"
        else:
            vis_params['min'], vis_params['max'] = 0.0, 1.0
            min_str, max_str = f"Current min: 0.00", f"Current max: 1.00"
    
    # Automatically scale the image to its min/max values
    else:

        # Get the min/max values of the layer
        min_max = image.reduceRegion(geometry=roi_geom, reducer=ee.Reducer.minMax(), maxPixels=1e13, tileScale=tile_scale, scale=reduce * scale)
        min_max = ee.Dictionary(min_max).values().getInfo()

        # Check that there an error has not occurred
        if min_max[0] is None or min_max[1] is None or min_max[0] == min_max[1]:
            raise EEException(f"Issue with scaling image to its min/max values (got min: {min_max[0]}, max: {min_max[1]}). To display the image, input your own values (e.g. -1 to 1 for NDVI)")

        # Normalise the image between the minimum and maximum values
        min_val, max_val = float(min_max[1]), float(min_max[0])

        # Mask the image by it's min and max values
        if layer == 'dem':
            image = image.visualize(min=float(min_val), max=float(max_val), palette=['blue', 'green', 'yellow', 'brown', 'white']).divide(255).multiply(ee.Terrain.hillshade(image).divide(255))
            vis_params['min'], vis_params['max'] = 0.0, 1.0
        else:
            vis_params['min'], vis_params['max'] = float(min_val), float(max_val)
        min_str, max_str = f"Current min: {float(min_val):0.2f}", f"Current max: {float(max_val):0.2f}"

    # Get the URL for the resulting image
    url = image_to_map_id(image, vis_params=vis_params)

    return url, window, min_str, max_str, warning

def get_samples_collection(year: str, roi: dict, ecosystem: dict, background: dict, window: int, scale: int, spacing: int, reduce: int, tile_scale: int, n_folds: int = 5, seed: int = 42) -> str:

    # Convert the RoI and ecosystem labels to GEE FeatureCollections
    roi_collection = ee.FeatureCollection(roi)

    # Get the RoI as a geometry
    roi_geom = roi_collection.geometry()

    # If using Landsat as the training data
    if int(year) < 2017:

        # Get the Landsat collection
        training_data = get_landsat_composite(year=year, 
                                            roi_geom=roi_geom, 
                                            scale=scale,
                                            window=window, 
                                            reduce=reduce,
                                            tile_scale=tile_scale)

    # If using AlphaEarth satellite embeddings as the training data
    elif int(year) >= 2017:

        # Get the start and end date to use for filtering
        start_date = ee.Date.fromYMD(int(year), 1, 1)
        end_date = start_date.advance(1, 'year')

        # Collect the AlphaEarth satellite embeddings and filter by year
        training_data = ee.ImageCollection("GOOGLE/SATELLITE_EMBEDDING/V1/ANNUAL").filterBounds(roi_geom).filterDate(start_date, end_date).median()

    # Reproject to the chosen scale
    training_data = training_data.reproject(crs='EPSG:4326', scale=scale).clipToCollection(roi_collection)

    # Convert the ecosystem and background labels to GEE FeatureCollections
    ecosystem_collection = ee.FeatureCollection(ecosystem)
    background_collection = ee.FeatureCollection(background)

    # If the ecosystem was labelled using points
    ecosystem_samples = training_data.sampleRegions(collection=ecosystem_collection, tileScale=tile_scale, geometries=True)
    background_samples = training_data.sampleRegions(collection=background_collection, tileScale=tile_scale, geometries=True)

    # Assign a validation fold to the samples, stratifying by class
    ecosystem_samples = ecosystem_samples.randomColumn(seed=seed).map(lambda feat: feat.set('fold', ee.Number(feat.get('random')).multiply(n_folds).floor()))
    background_samples = background_samples.randomColumn(seed=seed).map(lambda feat: feat.set('fold', ee.Number(feat.get('random')).multiply(n_folds).floor()))

    # Assign the class label to each sample
    ecosystem_samples = ecosystem_samples.map(lambda feat: feat.set('class', 1))
    background_samples = background_samples.map(lambda feat: feat.set('class', 0))

    # Filter out any non-essential properties
    if int(year) >= 2017 and int(year) <= 2025:
        predictors = [f'A{str(i).zfill(2)}' for i in range(64)]
    elif int(year) >= 1982 and int(year) < 2017:
        predictors = ['R', 'G', 'B', 'NDVI_med', 'NDVI_std', 'EVI_med', 'EVI_std', 'SAVI_med', 'SAVI_std', 'NDMI_med', 'NDMI_std', 'NDWI_med', 'NDBI_med', 'elevation', 'slope']
    else:
        raise ValueError("Year should be between 1982 and 2025")
    predictors = predictors + ['fold', 'class']
    ecosystem_samples = ecosystem_samples.map(lambda feat: feat.select(predictors))
    background_samples = background_samples.map(lambda feat: feat.select(predictors))
    
    # Get the samples as a client-side dictionary to be able to perform VIF
    samples_collection = ecosystem_samples.merge(background_samples).getInfo()

    # Check the format of the samples
    samples_collection, samples_error = check_geom(samples_collection)
    if samples_error:
        raise ValueError(samples_error)

    # # Get a list of the predictors
    # if int(year) >= 2017 and int(year) <= 2025:
    #     predictors = [f'A{str(i).zfill(2)}' for i in range(64)]
    # elif int(year) >= 1982 and int(year) < 2017:
    #     predictors = ['R', 'G', 'B', 'NDVI_med', 'NDVI_std', 'EVI_med', 'EVI_std', 'SAVI_med', 'SAVI_std', 'NDMI_med', 'NDMI_std', 'NDWI_med', 'NDBI_med', 'elevation', 'slope']
    # else:
    #     raise ValueError("Year should be between 1982 and 2025")

    # # Convert the samples to a dataframe
    # try:
    #     samples_df = pd.DataFrame([sample['properties'] for sample in samples['features']])[predictors]
    # except:
    #     raise ValueError(f"{predictors} {samples_collection.bandNames().getInfo()}")

    # # Calculate VIF for each predictior
    # vif_values = {col: variance_inflation_factor(samples_df[predictors].values, i) for i, col in enumerate(predictors)}
    # selected_predictors = [col for col, vif in vif_values.items() if vif < 5]

    # # Remove high VIF predictors (VIF > 5) from the samples
    # samples_collection = samples_collection.map(lambda feat: feat.select(selected_predictors)).getInfo()

    return samples_collection

def get_classification_url(roi: dict, samples: dict, scale: int, model_name: str, method: str, year: str, window: int, reduce: int, tile_scale: int = 1, n_folds: int = 5, seed: int = 42) -> Tuple[str, str]:
    """
    Get the URLs for the probability maps and classifications aggregated over N cross-validation folds.
    """

    # Classify the ecosystem
    all_probabilities, _ = classify_ecosystem(roi=roi,
                                            samples=samples,
                                            year=year,
                                            window=window,
                                            scale=scale,
                                            model_name=model_name,
                                            method=method,
                                            reduce=reduce,
                                            tile_scale=tile_scale,
                                            n_folds=n_folds,
                                            seed=seed)

    # Get the mean of the probabilities
    mean_probabilities = all_probabilities.mean()
    
    # Threshold the probabilities and take the modal classification
    classification = all_probabilities.map(lambda image: image.gte(0.5)).mode().toUint8()

    # Get the tile urls for the classification and probabilities
    prob_url = image_to_map_id(mean_probabilities, vis_params={'min': 0, 'max': 1, 'palette': ['#d7191c', '#fdae61', '#ffffc0', '#a6d96a', '#1a9641']})
    class_url = image_to_map_id(classification.selfMask(), vis_params={'min': 0, 'max': 1, 'palette': ['#FDBB13']})

    return prob_url, class_url

def generate_metrics(roi: dict, samples: dict, scale: int, model_name: str, method: str, year: str, window: int, reduce: int, tile_scale: int = 1, n_folds: int = 5, seed: int = 42) -> Tuple[str, float, float, float, float]:
    """
    Get the validation metrics over N cross-validation folds.
    """

    # Classify the ecosystem
    _, all_metrics = classify_ecosystem(roi=roi,
                                        samples=samples,
                                        year=year,
                                        window=window,
                                        scale=scale,
                                        model_name=model_name,
                                        method=method,
                                        reduce=reduce,
                                        tile_scale=tile_scale,
                                        n_folds=n_folds,
                                        seed=seed)
    
    # If more than one CV fold was performed
    if n_folds > 1 and n_folds <= 5:

        # Calculate the precision (consumer's accuracy)
        mean_P = 100 * all_metrics.aggregate_array('precision').reduce(reducer=ee.Reducer.mean()).getInfo()
        
        # Calculate the recall (producer's accuracy)
        mean_R = 100 * all_metrics.aggregate_array('recall').reduce(reducer=ee.Reducer.mean()).getInfo()
        
        # Calculate the F1-score (harmonic mean between precision and recall)
        mean_F1 = 100 * all_metrics.aggregate_array('f1_score').reduce(reducer=ee.Reducer.mean()).getInfo()
        
        # Calculate the overall accuracy (TP + TN / TP + TN + FP + FN)
        mean_Acc = 100 * all_metrics.aggregate_array('accuracy').reduce(reducer=ee.Reducer.mean()).getInfo()
    
        # Calculate the standard deviation of each metric
        stdev_P = 100 * all_metrics.aggregate_array('precision').reduce(reducer=ee.Reducer.stdDev()).getInfo()
        stdev_R = 100 * all_metrics.aggregate_array('recall').reduce(reducer=ee.Reducer.stdDev()).getInfo()
        stdev_F1 = 100 * all_metrics.aggregate_array('f1_score').reduce(reducer=ee.Reducer.stdDev()).getInfo()
        stdev_Acc = 100 * all_metrics.aggregate_array('accuracy').reduce(reducer=ee.Reducer.stdDev()).getInfo()

        return f"""
            Precision (Proportion of predicted ecosystem pixels that were correctly classified)
            Mean: {mean_P:0.0f}%
            Standard Deviation: {stdev_P:0.0f}%
            
            Recall (Proportion of genuine ecosystem pixels that were correctly classified)
            Mean: {mean_R:0.0f}%
            Standard Deviation: {stdev_R:0.0f}%
            
            F1-score (Harmonic mean between precision and recall)
            Mean: {mean_F1:0.0f}%
            Standard Deviation: {stdev_F1:0.0f}%
            
            Accuracy (Proportion of all pixels within the RoI that were correctly classified)
            Mean: {mean_Acc:0.0f}%
            Standard Deviation: {stdev_Acc:0.0f}%
            """

    # If only one fold was performed    
    elif n_folds == 1:

        # Get the metrics
        mean_P = 100 * all_metrics.get('precision').getInfo()
        mean_R = 100 * all_metrics.get('recall').getInfo()
        mean_F1 = 100 * all_metrics.get('f1_score').getInfo()
        mean_Acc = 100 * all_metrics.get('accuracy').getInfo()
    
        return f"""
            Precision (Proportion of predicted ecosystem pixels that were correctly classified)
            {mean_P:0.0f}%
            Recall (Proportion of genuine ecosystem pixels that were correctly classified)
            {mean_R:0.0f}%
            F1-score (Harmonic mean between precision and recall)
            {mean_F1:0.0f}%
            Accuracy Accuracy (Proportion of all pixels within the RoI that were correctly classified)
            {mean_Acc:0.0f}%
            """

    else:
        raise ValueError("Number of folds should be between 1 and 5")

def export_classification(user_name: str, roi: dict, samples: dict, scale: int, model_name: str, method: str, year: str, window: int, reduce: int, tile_scale: int = 1, n_folds: int = 5, seed: int = 42) -> Tuple[str, str, dict]:
    """
    Export the final ecosystem map EcoCAT's Google Cloud bucket.
    """
    
    # Classify the ecosystem
    all_probabilities, _ = classify_ecosystem(roi=roi,
                                    samples=samples,
                                    year=year,
                                    window=window,
                                    scale=scale,
                                    model_name=model_name,
                                    method=method,
                                    reduce=reduce,
                                    tile_scale=tile_scale,
                                    n_folds=n_folds,
                                    seed=seed)

    # Threshold the probabilities and take the modal classification
    classification = all_probabilities.map(lambda image: image.gte(0.5)).mode().toUint8().rename('ecosystem')

    # Set all masked pixels to zero
    classification = classification.unmask(0)

    # Define the filename
    file_name = f'classification_{user_name}_{year}_{scale}m'
    
    # Export the classification
    task = ee.batch.Export.image.toCloudStorage(image=classification,
                                                description=f"EcoCAT classification export for {user_name} at {dt.today()}",
                                                bucket='ecocat-classifications',
                                                fileNamePrefix=file_name,
                                                region=ee.FeatureCollection(roi).geometry().bounds(),
                                                scale=scale,
                                                crs='EPSG:4326',
                                                maxPixels=1e13,
                                                fileFormat='GeoTIFF',
                                                formatOptions={'cloudOptimized': True, 'noData': 0.0},
                                                skipEmptyTiles=True)

    # Start the export task
    task.start()

    return task, file_name

def get_task_status(user_dict: dict) -> str:
    """
    Get the task status of an export operation.
    """

    # Get the operation name
    name = user_dict['task']['operation_name']

    # Get the status
    metadata = ee.data.getOperation(name)
    status = metadata['metadata']['state']
    error = metadata.get('error')
    if error is not None:
        error_message = error['message']
    else:
        error_message = ""

    return status, error_message