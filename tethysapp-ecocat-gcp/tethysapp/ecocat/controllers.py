import os
import traceback
from django.contrib import messages
from django.http import JsonResponse, HttpResponseNotAllowed
from pyproj import CRS
from tethys_sdk.gizmos import Button, MapView, MVDraw, MVView, RangeSlider, SelectInput, TextInput, MVLayer, MVLegendClass
from tethys_sdk.permissions import has_permission
from tethys_sdk.routing import controller
from .app import App
from .gee.methods import *
from .gee.layers import LAYERS
from .gee.roi_assets import ROI_ASSETS
from .helpers import *
from .model import *

@controller(name='home')
def home(request):
    """
    Controller for the 'Home' page.
    """

    # If the user is going to the next page
    if request.POST:
        if 'next' in request.POST:
            return App.redirect(App.reverse('input'))

    # Button to move onto the next page
    next_button = Button(name='next',
                        display_text="First Step",
                        icon='chevron-right',
                        style='primary',
                        attributes={'form': 'next-form',
                                    'title': "Go to the 'User Input' page to define your Region of Interest (RoI) and assessment years"},
                        submit=True)

    context = {'next_button': next_button}
    
    return App.render(request, 'home.html', context)

@controller(name='input', app_workspace=True, user_workspace=True)
def input(request, app_workspace, user_workspace):
    """
    Controller for the 'User Input' page.
    """

    # Initialise the default values for the years, RoI and RoI selections
    default_years = None
    default_roi = ''
    default_asset = default_level1 = default_level2 = None
    default_buffer = 0

    # Initialise the options
    years_options = [("2025", '2025')]
    interval_options = []
    asset_options = []
    level1_options = []
    level2_options = []
    
    # Initialise the errors for displaying above the selector
    years_error = ""
    interval_error = ""
    asset_error = ""
    level1_error = ""
    level2_error = ""

    # Make sure to catch any errors to keep the tool running
    try:

        # Set the year options based on permissions
        if has_permission(request, 'time_series_enabled'):
            years_options = [(str(i), str(i)) for i in range(2025, 1982, -1)]
            interval_options = [("Every 10 years", '10'), ("Every 15 years", '15'), ("Every 20 years", '20')]

        # Define the initial GEE asset options
        if has_permission(request, 'wgsrpd_enabled'):
            asset_options = [(ROI_ASSETS[k]['display'], k) for k in ROI_ASSETS.keys()]
        else:
            asset_options = [(ROI_ASSETS[k]['display'], k) for k in ROI_ASSETS.keys() if not k.startswith('WGSRPD')]

        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        scale = settings_dict.get('scale', None)
        if scale is None:
            raise ValueError("Could not retrieve the map scale from the custom settings")

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # If the user input exists
        if user_dict:

            # Reset the selected year and class
            if user_dict.get('selection', None) is not None:
                user_dict.pop('selection')
                add_user_input(user_workspace.path, user_dict, 'input')

            # Get the assessment years
            years = user_dict.get('years', None)
            if years:
                default_years = years
            else:
                years_error = "Select one or more assessment years"
                interval_error = "OR choose an assessment interval"

            # Get the previous asset, level 1 and level 2 filter choices
            asset = user_dict.get('asset', None)
            level1 = user_dict.get('level1', None)
            level2 = user_dict.get('level2', None)
            buffer = user_dict.get('buffer', None)
            if all([asset, level1]):
                if 'WGSRPD' in asset:
                    level1 = int(level1)
                if (level2 is not None and level2 != []) and asset == 'FAO_GAUL_adm0':
                    level2_error = "This box cannot be selected if 'Country Boundaries' has been selected"
                elif (level2 is None or level2 == []) and asset != 'FAO_GAUL_adm0':
                    level2_error = "Please select a region"
                else:
                    default_asset = asset
                    default_level1 = level1
                    default_level2 = level2 if level2 else None
                    default_buffer = buffer
                    level1_options = [(ROI_ASSETS[asset]['level1'][k]['name'], k) for k in ROI_ASSETS[asset]['level1'].keys()]
                    level2_options = [(ROI_ASSETS[asset]['level1'][level1]['level2'][k]['name'], k) for k in ROI_ASSETS[asset]['level1'][level1]['level2'].keys()] if level2 else []
            elif asset:
                level1_error = "Please select a filter or a country"
            elif level1:
                asset_error = "Please select a catalogue"
        
        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')           

        # If RoI is present
        if roi:
            default_roi = roi

        # Check if there has been an error
        if years_error or interval_error or asset_error or level1_error or level2_error:
            raise ValueError("Please fix errors")
        
        # Handle form submission
        if request.POST:

            # If the example user input is to be used
            if 'example' in request.POST:

                # Get the user input as a dictionary if it exists
                user_dict = get_user_input(app_workspace.path, 'input')

                # Get the assessment years and the previous asset, level 1 and level 2 filter choices
                default_years = user_dict['years']
                default_asset = user_dict['asset']
                default_level1 = user_dict['level1']
                default_level2 = user_dict['level2']
                default_buffer = user_dict['buffer']

                # Get the new level 1 and level 2 options
                level1_options = [(ROI_ASSETS[default_asset]['level1'][k]['name'], k) for k in ROI_ASSETS[default_asset]['level1'].keys()]
                level2_options = [(ROI_ASSETS[default_asset]['level1'][default_level1]['level2'][k]['name'], k) for k in ROI_ASSETS[default_asset]['level1'][default_level1]['level2'].keys()] if default_level2 else []
            
                # Get the RoI as a GeoJSON if it exists
                default_roi = get_user_input(app_workspace.path, 'roi')

                # Remove all labels and samples if they exist
                for file in os.listdir(user_workspace.path):
                    if file.startswith('ecosystem') or file.startswith('background') or file.startswith('samples'):
                        os.remove(os.path.join(user_workspace.path, file))
        
                # Save the user input to the user's workspace
                add_user_input(user_workspace.path, user_dict, 'input')
                add_user_input(user_workspace.path, default_roi, 'roi')

                # Get the ecosystem and background labels for all years
                for y in default_years:
                    add_user_input(user_workspace.path, get_user_input(app_workspace.path, 'ecosystem', y), 'ecosystem', y)
                    add_user_input(user_workspace.path, get_user_input(app_workspace.path, 'background', y), 'background', y)

            # If the user input has been submitted
            elif 'submit' in request.POST:

                # Make sure the buffering is performed by default
                skip_buffer = False
                
                # Retrieve the user input
                years = request.POST.getlist('years', None)
                interval = request.POST.get('interval', None)
                roi = request.POST.get('geometry', None)
                buffer = int(request.POST.get('buffer', None))
                
                # Check whether a RoI has been selected from the list of assets
                asset = request.POST.get('asset', None)
                level1 = request.POST.get('level1', None)
                level2 = request.POST.getlist('level2', None)

                # If a RoI has been selected
                if all([asset, level1]):

                    # Convert key to integer for WGSRPD layers
                    if 'WGSRPD' in asset:
                        level1 = int(level1)

                    # Check that the level 2 option has not been selected if using 'Country Boundaries'
                    if (level2 is not None and level2 != []) and asset == 'FAO_GAUL_adm0':
                        level2_error = "This box cannot be selected if 'Country Boundaries' has been selected"

                    # Check that the level 2 option is not missing
                    elif (level2 is None or level2 == []) and asset != 'FAO_GAUL_adm0':
                        level2_error = "Please select a region"

                    else:

                        # Check that the RoI options have been changed since the last user input
                        level2 = None if level2 == [] else level2
                        if (asset != default_asset or level1 != default_level1 or level2 != default_level2) or buffer != default_buffer or roi == '':
                            
                            # Get the RoI from GEE
                            roi = get_region_of_interest(asset=asset, level1=level1, level2=level2)

                            # Reset the default values
                            default_asset = asset
                            default_level1 = level1
                            default_level2 = level2 if level2 else None
                            level1_options = [(ROI_ASSETS[asset]['level1'][k]['name'], k) for k in ROI_ASSETS[asset]['level1'].keys()]
                            level2_options = [(ROI_ASSETS[asset]['level1'][level1]['level2'][k]['name'], k) for k in ROI_ASSETS[asset]['level1'][level1]['level2'].keys()] if level2 else []

                            # Make sure the buffering is performed
                            skip_buffer = False

                        # Otherwise, skip the buffering
                        else:
                            skip_buffer = True

                # Check if not all of the options were properly selected
                elif asset:
                    level1_error = "Please select a filter or a country"
                elif level1:
                    asset_error = "Please select a catalogue"
                
                # Check whether an RoI file was uploaded
                if request.FILES and 'roi-file' in request.FILES:

                    # Handle the upload
                    roi = handle_upload(request, id='roi-file')

                    # Reset the default values
                    default_asset = default_level1 = default_level2 = None

                    # Make sure the buffering is performed
                    skip_buffer = False

                # Validate the assessment year input
                if all([years, interval]) or not any([years, interval]):
                    years_error = "Select one or more assessment years"
                    interval_error = "OR choose an assessment interval"
                else:
                    if years:
                        years = sorted(years, reverse=True)
                    if interval:
                        years = [str(year) for year in range(2025, 1983, -int(interval))]
                    default_years = years

                    # Check that the scale is at least 30m/px if using years before 2017
                    if scale < 30 and not all([int(year) >= 2017 for year in years]):
                        raise ValueError("Map scale must be greater than or equal to 30 m/px if years before 2017 are selected")

                # Validate the RoI input
                if roi:

                    # Convert the RoI into a FeatureCollection
                    roi, asset_error = check_geom(roi, geom_type='roi')
                    if len(roi['features']) == 0:
                        roi = ''
                    
                    # If a non-zero buffer is specified
                    if buffer and not skip_buffer:

                        # Buffer the RoI
                        roi, asset_error = check_geom(buffer_collection(roi, buffer), geom_type='roi')
                        if len(roi['features']) == 0:
                            roi = ''

                    # Check the size of the RoI
                    n_pixels = check_area(roi, scale)
                    if calculate_area(roi) > 1e12:
                        asset_error = "Please use a smaller RoI"
                        raise ValueError(f"The chosen Region of Interest (RoI) is likely to be too large regardless of the map scale used. Please use a smaller RoI, such as a specific admin region instead of an entire country.")
                    if n_pixels > 5e7:
                        asset_error = "Try using a smaller RoI"
                        raise ValueError(f"There are too many pixels within the chosen Region of Interest (RoI). Please use a smaller RoI, or increase the map scale (recommended value for this RoI: {np.ceil(np.sqrt(calculate_area(roi) / 5e7) / 100) * 100:0.0f})")
                    
                elif not (asset_error or level1_error or level2_error):
                    asset_error = "The Region of Interest (RoI) is required"

                # Reassign the default value for the RoI and buffer
                default_buffer = buffer
                if roi and asset_error == "":
                    default_roi = roi

                # Check if there has been an error
                if years_error or interval_error or asset_error or level1_error or level2_error:
                    raise ValueError("Please fix errors")
                
                # Persist user inputs
                user_dict = {'years': default_years}
                if all([default_asset, default_level1]):
                    user_dict.update({'asset': default_asset, 'level1': default_level1, 'buffer': default_buffer})
                    if default_level2:
                        user_dict['level2'] = default_level2
                add_user_input(user_workspace.path, user_dict, 'input')
                add_user_input(user_workspace.path, roi, 'roi')

                # Remove all labels and samples if they exist
                for file in os.listdir(user_workspace.path):
                    if file.startswith('ecosystem') or file.startswith('background') or file.startswith('samples'):
                        os.remove(os.path.join(user_workspace.path, file))

            # If the user input is to be deleted
            elif 'reset' in request.POST:

                # Reset the default values
                default_years = None
                default_roi = ''
                default_asset = default_level1 = default_level2 = None
                default_buffer = 0

                # Remove the user input
                input_path = os.path.join(user_workspace.path, 'user_input.json')
                if os.path.exists(input_path):
                    os.remove(input_path)

                # Remove the RoI
                roi_path = os.path.join(user_workspace.path, 'region_of_interest.geojson')
                if os.path.exists(roi_path):
                    os.remove(roi_path)

                # Remove all labels and samples if they exist
                for file in os.listdir(user_workspace.path):
                    if file.startswith('ecosystem') or file.startswith('background') or file.startswith('samples'):
                        os.remove(os.path.join(user_workspace.path, file))

            # If the user is going to the next page
            elif 'next' in request.POST:

                # Check the user input and RoI files exists
                input_path = os.path.join(user_workspace.path, 'user_input.json')
                roi_path = os.path.join(user_workspace.path, 'region_of_interest.geojson')
                if os.path.exists(input_path) and os.path.exists(roi_path):
                    return App.redirect(App.reverse('labelling'))
                else:
                    raise OSError("Not all user input has been submitted yet")

    # Raise any errors as a message
    except Exception:
        messages.error(request, f"{traceback.format_exc()}")

    # Set the drawing options for the map
    drawing_options = MVDraw(controls=['Pan', 'Modify', 'Delete', 'Move', 'Polygon', 'Box'],
                            initial='Pan',
                            initial_features=default_roi,
                            output_format='GeoJSON',
                            line_color='rgba(0, 0, 255, 1.0)',
                            fill_color="rgba(0, 0, 255, 0.1)",
                            legend_title="Region of Interest")
    
    # Centre the initial view of the map on the RoI if it exists
    if default_roi:
        initial_view = MVView(projection='EPSG:4326', extent=calculate_extent(default_roi), maxZoom=18, minZoom=2)

    # Otherwise, centre on RBG Kew
    else:
        initial_view = MVView(projection='EPSG:4326', center=[0, 0], zoom=2, maxZoom=18, minZoom=2)

    # Map view for drawing and displaying the chosen RoI
    map_view = MapView(height='100%',
                        width='100%',
                        controls=['ZoomSlider', 'FullScreen'],
                        draw=drawing_options,
                        view=initial_view,
                        basemap=[
                            {'OpenStreetMap': {'control_label': 'Default'}},
                            # {'ESRI': {'layer': 'World_Imagery', 'control_label': 'Satellite'}}
                            ],
                        legend=True)
    
    # Select options for the GEE asset to use as a RoI
    asset_input = SelectInput(name='asset',
                            display_text="",
                            options=asset_options,
                            initial=default_asset,
                            error=asset_error,
                            select2_options={'placeholder': "e.g. Country Boundaries"},
                            attributes={'form': 'input-form'})

    # Select options for the category of the GEE asset
    level1_input = SelectInput(name='level1',
                            display_text="",
                            options=level1_options,
                            initial=default_level1,
                            error=level1_error,
                            select2_options={'placeholder': ""},
                            disabled=False if default_level1 else True,
                            attributes={'form': 'input-form'})
    
    # Select options for the boundary within the filtered GEE asset
    level2_input = SelectInput(name='level2',
                            display_text="",
                            options=level2_options,
                            initial=default_level2,
                            error=level2_error,
                            select2_options={'placeholder': ""},
                            disabled=False if default_level2 else True,
                            multiple=True,
                            attributes={'form': 'input-form'})
    
    # Range slider for buffer selection
    buffer_input = RangeSlider(name='buffer',
                            display_text="",
                            min=0,
                            max=50,
                            initial=default_buffer,
                            step=1,
                            attributes={'form': 'input-form'})

    # Select options for the assessment year(s)
    years_input = SelectInput(name='years',
                            display_text='',
                            options=years_options,
                            initial=default_years,
                            error=years_error,
                            multiple=True,
                            select2_options={'placeholder': "e.g. 2025, 2005, 1985"},
                            attributes={'form': 'input-form'})

    # Select options for the assessment interval
    interval_input = SelectInput(name='interval',
                            display_text='',
                            options=interval_options,
                            error=interval_error,
                            select2_options={'placeholder': "e.g. Every 20 years"},
                            attributes={'form': 'input-form'})
    
    # Button to delete all current user inputs
    reset_button = Button(name='reset',
                        display_text="Delete Inputs",
                        icon='trash3',
                        style='danger',
                        attributes={'form': 'input-form',
                                    'title': "Delete the chosen assessment year(s) and RoI. This will also delete any labelling or ecosystem maps that have been created so far."},
                        submit=True)
    
    # Button to use the example user inputs
    example_button = Button(name='example',
                        display_text="Use Example",
                        icon='archive',
                        style='secondary',
                        attributes={'form': 'input-form',
                                    'title': "Use the assessment years, RoI and labels already created for an example ecosystem (the Itigi-Sumbu thicket found in Tanzania)."},
                        submit=True)
    
    # Button to download the RoI as a GeoJSON
    generate_button = Button(name='generate',
                        display_text="Download RoI",
                        icon='download',
                        style='secondary',
                        attributes={'id': 'generate',
                                    'title': "Download the current RoI shown on screen as a GeoJSON. This can be used to re-upload to the tool in future."})
    
    # Button to save the user inputs
    submit_button = Button(name='submit',
                        display_text="Save Inputs",
                        icon='floppy',
                        style='success',
                        attributes={'id': 'submit',
                                    'form': 'input-form',
                                    'title': "Save your chosen Region of Interest (RoI) and assessment year(s) to be able to progress to the next step ('Labelling')."},
                        submit=True)
    
    # Button to move onto the next page
    next_button = Button(name='next',
                        display_text="Next Page",
                        icon='chevron-right',
                        style='primary',
                        attributes={'form': 'next-form',
                                    'title': "Go to the 'Labelling' page, provided that all user inputs have been saved."},
                        submit=True)

    context = {'map_view': map_view,
            'years_input': years_input,
            'interval_input': interval_input,
            'asset_input': asset_input,
            'level1_input': level1_input,
            'level2_input': level2_input,
            'buffer_input': buffer_input,
            'reset_button': reset_button,
            'example_button': example_button,
            'generate_button': generate_button,
            'submit_button': submit_button,
            'next_button': next_button,
            'assets': ROI_ASSETS}
    
    return App.render(request, 'input.html', context)

@controller(name='labelling', app_workspace=True, user_workspace=True)
def labelling(request, app_workspace, user_workspace):
    """
    Controller for the 'Labelling' page.
    """

    # Initialise the default year, class, layer and RoI
    default_year = default_class_name = None
    layer = None
    roi = ''

    # Initialise the year and layer options
    year_options = []
    layer_options = []

    # Initialise the error messages
    year_error = ""
    class_error = ""

    # Initialise the drawing options and map layers
    drawing_options = None
    map_layers = []

    # Set the default values of the ecosystem/background labels
    ecosystem = background = None

    # Initialise the map view
    initial_view = MVView(projection='EPSG:4326', center=[0, 0], zoom=2, maxZoom=18, minZoom=2)

    # Make sure to catch any errors to keep the tool running
    try:

        # Get the layer options
        layer_ids = LAYERS.keys()
        layer_names = [LAYERS[l]['name'] for l in layer_ids]

        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        incrs = settings_dict.get('incrs', None)
        scale = settings_dict.get('scale', None)
        spacing = settings_dict.get('spacing', None)
        if incrs is None or scale is None or spacing is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')

        # Check that all user input has been created
        if user_dict and roi:

            # Create the layer options based on the selected assessment years
            year_options = [(year, year) for year in user_dict['years']]

            # Get the previously selected year and class
            if user_dict.get('selection', None) is not None:
                default_year = user_dict['selection'].get('year', None)
                default_class_name = user_dict['selection'].get('class', None)

            # Otherwise, set the default year if only one year chosen
            elif len(year_options) == 1:
                default_year = user_dict['years'][0]
                if default_class_name is None:
                    default_class_name = 'ecosystem'

        else:
            raise OSError("Please complete the 'User Input' page before labelling")

        # Centre the map view on the RoI
        initial_view = MVView(projection='EPSG:4326', extent=calculate_extent(roi), maxZoom=18, minZoom=2)

        # Add the RoI to the map
        roi_layer = MVLayer(source='GeoJSON',
                            options=roi,
                            layer_options={'style': {'ol.style.Style': {'stroke': {'ol.style.Stroke': {'color': 'rgba(0, 0, 255, 1.0)', 'width': 2}}}}},
                            legend_title="Region of Interest",
                            legend_extent=calculate_extent(roi),
                            legend_classes=[])
        map_layers.append(roi_layer)

        # Get the ecosystem labels and background labels as GeoJSONs if they exist
        if default_year:
            ecosystem = get_user_input(user_workspace.path, 'ecosystem', default_year)
            background = get_user_input(user_workspace.path, 'background', default_year)

        # Handle form submission
        if request.POST:

            # Retrieve the the year, class, layer and current geometries
            year = request.POST.get('year', None)
            class_name = request.POST.get('class', None)
            layer = request.POST.get('layer', None)
            geoms = request.POST.get('geometry', None)

            # Set the class to ecosystem as long as the year is provided
            if year and not class_name:
                class_name = 'ecosystem'

            # If the labels are to be saved/uploaded
            if 'save' in request.POST:

                # Check that the year has been provided
                if year:

                    # Record the window for collecting images for each assessment year
                    if user_dict.get(str(year), None) is None:
                        user_dict[str(year)] = {}

                    # If no samples have been uploaded, check that the class has been provided
                    if class_name:
                    
                        # Retrieve uploaded labels
                        if request.FILES and 'label-file' in request.FILES:
                            geoms = handle_upload(request, id='label-file')
                        
                        # If there are labels
                        if geoms:

                            # Check that the labels are valid
                            geoms, geoms_error = check_geom(geoms)
                            if not geoms_error:

                                # Remove the classification info from the user input if it exists
                                for key in ['prob_url', 'class_url', 'task', 'samples']:
                                    if user_dict[str(year)].get(key, None) is not None:
                                        user_dict[str(year)].pop(key)

                                # Save the user input and labels
                                add_user_input(user_workspace.path, user_dict, 'input')
                                add_user_input(user_workspace.path, geoms, class_name, year)

                                # Remove the samples
                                samples_path = os.path.join(user_workspace.path, f'samples_{year}.geojson')
                                if os.path.exists(samples_path):
                                    os.remove(samples_path)
                                
                            else:
                                raise ValueError(geoms_error)

                        elif not samples:
                            raise ValueError(f"Please create {class_name} labels")
                        
                    # Show error if the class is missing
                    else:
                        class_error = "Please select a class"
                        raise ValueError("Please fix errors")

                # Show error if the year is missing
                else:
                    year_error = "Please select an assessment period"
                    raise ValueError("Please fix errors")

            # If polygon labels need to be converted to points
            if 'points' in request.POST:

                # Check that the year has been provided
                if year:

                    # Check that the class has been provided
                    if class_name:

                        # Get the labels from the relevant class
                        saved_geoms = get_user_input(user_workspace.path, class_name, default_year)

                        # Check that there are saved labels
                        if saved_geoms:

                            # Check that the geometry is valid
                            saved_geoms, saved_geoms_error = check_geom(saved_geoms)
                            if saved_geoms_error and not saved_geoms_error.startswith("More than one geometry type found"):
                                raise ValueError(saved_geoms_error)

                            # Convert any polygons to points with a set spacing
                            point_geoms = convert_polygons_to_points(saved_geoms, scale, spacing)

                            # Check that the geometry is still valid
                            point_geoms, point_geoms_error = check_geom(point_geoms)
                            if point_geoms_error:
                                raise ValueError(point_geoms_error)

                            # Remove the classification info from the user input if it exists
                            for key in ['prob_url', 'class_url', 'task', 'samples']:
                                if user_dict[str(year)].get(key, None) is not None:
                                    user_dict[str(year)].pop(key)

                            # Save the user input and labels
                            add_user_input(user_workspace.path, user_dict, 'input')
                            add_user_input(user_workspace.path, point_geoms, class_name, year)

                            # Remove the samples
                            samples_path = os.path.join(user_workspace.path, f'samples_{year}.geojson')
                            if os.path.exists(samples_path):
                                os.remove(samples_path)

                        else:
                            raise ValueError(f"No {class_name} labels have been saved yet for {year}")

                    # Show error if the class is missing
                    else:
                        class_error = "Please select a class"
                    
                # Show error if the year is missing
                else:
                    year_error = "Please select an assessment period"

                # Raise errors
                if year_error or class_error:
                    raise ValueError("Please fix errors")

            # If the labels are to be deleted
            if 'delete' in request.POST:

                # Check that the year has been provided
                if year:

                    # Check that there are labels to delete
                    if user_dict.get(str(year), None) is None:
                        raise OSError(f"No labels have been saved yet for {year}, so none could be deleted")
                    
                    # Check that the class has been provided
                    if class_name:
                        
                        # Reset the default geometries
                        if class_name == 'ecosystem':
                            ecosystem = None
                        elif class_name == 'background':
                            background = None

                        # Remove the ecosystem/background labels if they exist
                        labels_path = os.path.join(user_workspace.path, f'{class_name}_labels_{year}.geojson')
                        if os.path.exists(labels_path):
                            os.remove(labels_path)
                            samples_path = os.path.join(user_workspace.path, f'samples_{year}.geojson')
                            if os.path.exists(samples_path):
                                os.remove(samples_path)

                    # Show error if the class is missing
                    else:
                        class_error = "Please select a class"
                        raise ValueError("Please fix errors")

                    # Remove the classification info from the user input if it exists
                    for key in ['prob_url', 'class_url', 'task', 'samples']:
                        if user_dict[str(year)].get(key, None) is not None:
                            user_dict[str(year)].pop(key)

                    # Update the user input
                    add_user_input(user_workspace.path, user_dict, 'input')  

                    # Remove the samples
                    samples_path = os.path.join(user_workspace.path, f'samples_{year}.geojson')
                    if os.path.exists(samples_path):
                        os.remove(samples_path)
                
                # Show error if the year is missing
                else:
                    year_error = "Please select an assessment period"
                    raise ValueError("Please fix errors")

            # If the year or class have been changed
            if 'year' in request.POST or 'class' in request.POST:

                # Check that the year has been provided
                if year:

                    # Check that the class has been provided
                    if class_name:

                        # If the current year or class have been changed
                        if default_year != year or default_class_name != class_name:

                            # Save the current geometries on screen so that any changes made between saving are not lost
                            if geoms and default_year is not None and default_class_name is not None:

                                # Check that the geometries are valid
                                geoms, geoms_error = check_geom(geoms)
                                if not geoms_error:

                                    # Remove the classification info from the user input if it exists
                                    for key in ['prob_url', 'class_url', 'task']:
                                        if user_dict[str(default_year)].get(key, None) is not None:
                                            user_dict[str(default_year)].pop(key)

                                    # Save the labels for the previous combination of year and class
                                    add_user_input(user_workspace.path, geoms, default_class_name, default_year)

                                else:
                                    raise ValueError(geoms_error)

                            # Update the selected year and class
                            user_dict['selection'] = {'class': class_name, 'year': year}
                            add_user_input(user_workspace.path, user_dict, 'input')

                    # Get the samples as a GeoJSON if they exist
                    samples = get_user_input(user_workspace.path, 'samples', year)

                    # Get the ecosystem labels and background labels as GeoJSONs if they exist
                    ecosystem = get_user_input(user_workspace.path, 'ecosystem', year)
                    background = get_user_input(user_workspace.path, 'background', year)

            # If the user is going to the next page
            if 'next' in request.POST:

                # Check that ecosystem and background labels exist for at least one year
                labelled_years = []
                user_files = os.listdir(user_workspace.path)
                for y in user_dict['years']:
                    if f'ecosystem_labels_{y}.geojson' in user_files and f'background_labels_{y}.geojson' in user_files:
                        labelled_years.append(str(y))
                if len(labelled_years) == 0:
                    raise KeyError(f"Please fully label at least one assessment year in the 'Labelling' page before attempting mapping")
                
                # Reset the selected year and class
                if user_dict.get('selection', None) is not None:
                    user_dict.pop('selection')
                    add_user_input(user_workspace.path, user_dict, 'input')

                # Otherwise, redirect to the 'Mapping' page
                return App.redirect(App.reverse('mapping'))

            # Reset the default values
            default_year = year
            default_class_name = class_name

        # Check the sizes of the ecosystem and background labels
        ecosystem_size = 0
        background_size = 0
        if ecosystem is not None:
            ecosystem_size = os.path.getsize(os.path.join(user_workspace.path, f'ecosystem_labels_{default_year}.geojson'))        
        if background is not None:
            background_size = os.path.getsize(os.path.join(user_workspace.path, f'background_labels_{default_year}.geojson'))        
        if ecosystem_size + background_size > 2000000:
            ecosystem = background = None
            raise OSError(f"The file size of your labels is too large ({ecosystem_size + background_size:0.0f} bytes) to display on screen, but have been saved.")

    # Raise any errors
    except Exception:
        messages.error(request, f"{traceback.format_exc()}")

    # If the ecosystem is being labelled
    if default_class_name == 'ecosystem':
        
        # Set the drawing options
        drawing_options = MVDraw(controls=['Pan', 'Modify', 'Delete', 'Move', 'Point', 'Polygon'],
                                initial='Pan',
                                initial_features=ecosystem,
                                output_format='GeoJSON',
                                line_color='rgba(0, 255, 0, 1.0)',
                                fill_color='rgba(0, 255, 0, 0.1)',
                                point_color='rgba(0, 255, 0, 1.0)',
                                legend_title="Ecosystem")
        
        # Add the background labels as a MapView layer (not editable)
        if background is not None:
            background_layer = MVLayer(source='GeoJSON',
                                    options=background,
                                    layer_options={'style': {'ol.style.Style': {'image': {'ol.style.Circle': {'fill': {'ol.style.Fill': {'color': 'rgba(255, 0, 0, 1.0)'}}, 'radius': 4}},
                                                                                'stroke': {'ol.style.Stroke': {'color': 'rgba(255, 0, 0, 1.0)', 'width': 2}},
                                                                                'fill': {'ol.style.Fill': {'color': 'rgba(255, 0, 0, 0.1)'}}}}},
                                    legend_title="Background",
                                    legend_extent=calculate_extent(background),
                                    legend_classes=[],
                                    editable=False,
                                    feature_selection=False)
            map_layers.insert(0, background_layer)

    # If the background is being labelled
    elif default_class_name == 'background':

        # Set the drawing options
        drawing_options = MVDraw(controls=['Pan', 'Modify', 'Delete', 'Move', 'Point', 'Polygon'],
                                initial='Pan',
                                initial_features=background,
                                output_format='GeoJSON',
                                line_color='rgba(255, 0, 0, 1.0)',
                                fill_color='rgba(255, 0, 0, 0.1)',
                                point_color='rgba(255, 0, 0, 1.0)',
                                legend_title="Background")

        # Add the ecosystem labels as a MapView layer (not editable)
        if ecosystem is not None:
            ecosystem_layer = MVLayer(source='GeoJSON',
                                    options=ecosystem,
                                    layer_options={'style': {'ol.style.Style': {'image': {'ol.style.Circle': {'fill': {'ol.style.Fill': {'color': 'rgba(0, 255, 0, 1.0)'}}, 'radius': 4}},
                                                                                'stroke': {'ol.style.Stroke': {'color': 'rgba(0, 255, 0, 1.0)', 'width': 2}},
                                                                                'fill': {'ol.style.Fill': {'color': 'rgba(0, 255, 0, 0.1)'}}}}},
                                    legend_title="Ecosystem",
                                    legend_extent=calculate_extent(ecosystem),
                                    legend_classes=[],
                                    editable=False,
                                    feature_selection=False)
            map_layers.insert(0, ecosystem_layer)
        
    # Map view for drawing and displaying ecosystem and background labels for each assessment year
    map_view = MapView(height='100%',
                    width='100%',
                    view=initial_view,
                    layers=map_layers,
                    draw=drawing_options,
                    controls=['ZoomSlider', 'FullScreen'],
                    basemap=[
                        {'OpenStreetMap': {'control_label': 'Default'}},
                        # {'ESRI': {'layer': 'World_Imagery', 'control_label': 'Satellite'}}
                        ],
                    legend=True,
                    attributes={'id': 'map_view'})
    
    # Select options for the assessment year
    year_input = SelectInput(name='year',
                            display_text="",
                            options=year_options,
                            initial=default_year,
                            error=year_error,
                            select2_options={'placeholder': 'Select a year'},
                            attributes={'form': 'label-form',
                                        'id': 'year'})

    # Select options for the remote-sensing layer to be shown on the map
    if default_year:
        layer_options = [(layer_name, layer_id) for layer_name, layer_id in zip(layer_names, layer_ids) if int(default_year) >= LAYERS[layer_id]['start'] and int(default_year) <= LAYERS[layer_id]['end'] and layer_id != 'wdpa']
    layer_input = SelectInput(name='layer',
                            display_text="",
                            options=layer_options,
                            initial=layer,
                            select2_options={'placeholder': 'Pick a type of satellite data'},
                            attributes={'id': 'layer',
                                        'form': 'label-form'})
    
    # Text input for the minimum value for the visualisation parameters
    min_input = TextInput(name='min',
                        display_text="",
                        initial=None,
                        placeholder="Min value (e.g. -1 for NDVI)",
                        attributes={'id': 'min',
                                    'title': "Some typical minimum values are visible image = 0, spectral indices = -1, slope = 0"})

    # Text input for the maximum value for the visualisation parameters
    max_input = TextInput(name='max',
                        display_text="",
                        initial=None,
                        placeholder="Max value (e.g. 1 for NDVI)",
                        attributes={'id': 'max',
                                    'title': "Some typical maximum values are visible image = 0.3, spectral indices = 1, slope = 90"})
    
    # Display how many labels have been made so far
    if ecosystem is not None:
        if ecosystem['features'][0]['geometry']['type'] == 'Polygon':
            ecosystem_str = f"Ecosystem ({calculate_area(ecosystem)/1e6:0.0f} km^2)"
        elif ecosystem['features'][0]['geometry']['type'] == 'Point':
            ecosystem_str = f"Ecosystem ({len(ecosystem['features'])} pts)"
    else:
        ecosystem_str = "Ecosystem"
    if background is not None:
        if background['features'][0]['geometry']['type'] == 'Polygon':
            background_str = f"Background ({calculate_area(background)/1e6:0.0f} km^2)"
        elif background['features'][0]['geometry']['type'] == 'Point':
            background_str = f"Background ({len(background['features'])} pts)"
    else:
        background_str = "Background"

    # Select options for the target class being labelled
    class_input = SelectInput(name='class',
                            display_text="",
                            options=[(ecosystem_str, 'ecosystem'), (background_str, 'background')],
                            initial=default_class_name,
                            error=class_error,
                            select2_options={'placeholder': 'Select a target class'},
                            attributes={'form': 'label-form',
                                        'id': 'class'})
    
    # Button to load the map
    load_button = Button(name='load',
                        display_text="Load Image",
                        icon='image',
                        style='secondary',
                        attributes={'id': 'load'})

    # Button to delete the labels of the selected class, or any training samples that have been uploaded
    delete_button = Button(name='delete',
                        display_text=f"Delete Labels",
                        icon='trash3',
                        style='danger',
                        attributes={'form': 'label-form',
                                    'title': "Delete all labels for your selected assessment year and target class."},
                        submit=True)

    # Button to download the current polygon labels as points
    points_button = Button(name='points',
                        display_text="Convert to Points",
                        icon='arrow-left-right',
                        style='secondary',
                        attributes={'id': 'points',
                                    'form': 'label-form',
                                    'title': "Convert any polygon labels for your selected class into points. This will also work if you currently have a mix of polygon and point labels, meaning that you can iteratively draw more polygons and convert to points without overwriting any existing points."},
                        submit=True)
    
    # Button to download the current labels of the selected class
    labels_button = Button(name='labels',
                        display_text=f"Download Labels",
                        icon='download',
                        style='secondary',
                        attributes={'id': 'labels',
                                    'title': "Download the labels for your selected assessment year and target class as a GeoJSON."})

    # Button to save the current drawn or uploaded labels or training samples
    save_button = Button(name='save',
                        display_text=f"Save/Upload Labels",
                        icon='floppy',
                        style='success',
                        attributes={'form': 'label-form',
                                    'title': "Save or upload your labels for your selected assessment year and target class."},
                        submit=True)

    # Button to move to the next page
    next_button = Button(name='next',
                        display_text="Next Step",
                        icon='chevron-right',
                        style='primary',
                        attributes={'form': 'next-form',
                                    'title': "Go to the 'Mapping' page, provided ecosystem and background labels have been created for all assessment years."},
                        submit=True)
    
    context = {'map_view': map_view,
            'year_input': year_input,
            'class_input': class_input,
            'layer_input': layer_input,
            'min_input': min_input,
            'max_input': max_input,
            'load_button': load_button,
            'delete_button': delete_button,
            'points_button': points_button,
            'labels_button': labels_button,
            'save_button': save_button,
            'next_button': next_button}

    return App.render(request, 'labelling.html', context)

@controller(name='mapping', app_workspace=True, user_workspace=True)
def mapping(request, app_workspace, user_workspace):
    """
    Controller for the 'Mapping' page.
    """

    # Initialise the default year and layer choice
    year = layer = None

    # Initialise the samples placeholder
    samples_placeholder = "Select a method"

    # Initialise the error messages
    year_error = ""
    samples_error = ""

    # Initialise the map layers, year and layer/sample options
    map_layers = []
    year_options = []
    layer_options = []
    samples_options = []

    # Initialise the map view
    initial_view = MVView(projection='EPSG:4326', center=[0, 0], zoom=2, maxZoom=18, minZoom=2)

    # Make sure to catch any errors to keep the tool running
    try:

        # Get the layer options
        layer_ids = LAYERS.keys()
        layer_names = [LAYERS[l]['name'] for l in layer_ids]

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')

        # Check that all user input has been created
        if user_dict and roi:
            
            # Check that ecosystem and background labels exist for at least one year
            labelled_years = []
            user_files = os.listdir(user_workspace.path)
            for y in user_dict['years']:
                if f'ecosystem_labels_{y}.geojson' in user_files and f'background_labels_{y}.geojson' in user_files:
                    labelled_years.append(str(y))
            if len(labelled_years) == 0:
                raise KeyError(f"Please fully label at least one assessment year in the 'Labelling' page before attempting mapping")

            # Create the layer options based on the selected assessment years
            year_options = [(year, year) for year in user_dict['years']]

            # Set the default year if only one year chosen
            if len(year_options) == 1:
                year = user_dict['years'][0]
                if year in labelled_years:
                    samples_options.append((f"Generate dataset for {year}", year))

            # Reset the selected year and class
            if user_dict.get('selection', None) is not None:
                user_dict.pop('selection')
                add_user_input(user_workspace.path, user_dict, 'input')

        else:
            raise OSError("Please complete the 'User Input' and 'Labelling' pages before attempting mapping")

        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")

        # Get the current custom settings
        scale = settings_dict.get('scale', None)
        spacing = settings_dict.get('spacing', None)
        reduce = settings_dict.get('reduce', None)
        if scale is None or spacing is None or reduce is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Centre the map view on the RoI
        initial_view = MVView(projection='EPSG:4326', extent=calculate_extent(roi), maxZoom=18, minZoom=2)
    
        # Add the RoI to the map
        roi_layer = MVLayer(source='GeoJSON',
                            options=roi,
                            layer_options={'style': {'ol.style.Style': {'stroke': {'ol.style.Stroke': {'color': 'rgba(0, 0, 255, 1.0)', 'width': 2}}}}},
                            legend_title="Region of Interest",
                            legend_extent=calculate_extent(roi))
        map_layers.append(roi_layer)
    
        # Check if labels have been uploaded
        if request.POST:

            # Get the layer and year choices
            layer = request.POST.get('layer', None)
            year = request.POST.get('year', None)

            # If a year is chosen
            if year:

                # If the year isn't automatically populated
                if len(year_options) > 1:

                    # Add an option to generate new samples for this year
                    if year in labelled_years:
                        samples_options.append((f"Generate dataset for {year}", year))

                    # Add options to reuse samples from other years where they exist
                    samples_options.extend([(f"Reuse dataset from {y}", y) for y in user_dict['years'] if f'samples_{y}.geojson' in user_files and y != year])

                # If samples exist for this year, return how many there are
                if f'samples_{year}.geojson' in user_files:

                    # Calculate total number of samples
                    n_samples = len(get_user_input(user_workspace.path, 'samples', year)['features'])

                    # Display the number of samples as the placeholder
                    samples_placeholder = f"{n_samples} samples for {year}"

                # Otherwise, if samples are being reused
                elif user_dict.get(str(year), None) is not None:

                    # Find which year samples are being reused from
                    reused_year = user_dict[str(year)].get('samples', None)

                    # Check that the samples exist
                    if reused_year is not None:
                        if f'samples_{reused_year}.geojson' in user_files:

                            # Calculate total number of samples
                            n_samples = len(get_user_input(user_workspace.path, 'samples', reused_year)['features'])
        
                            # Display the number of samples as the placeholder
                            samples_placeholder = f"{n_samples} samples for {year}"

                        else:
                            raise OSError(f"Could not find samples for {reused_year}")

    # Raise any errors
    except Exception:
        messages.error(request, f"{traceback.format_exc()}")

    # Map view for displaying the classification results and overlays
    map_view = MapView(height='100%',
                    width='100%',
                    layers=map_layers,
                    controls=['ZoomSlider', 'FullScreen'],
                    basemap=[
                        {'OpenStreetMap': {'control_label': 'Default'}},
                        # {'ESRI': {'layer': 'World_Imagery', 'control_label': 'Satellite'}}
                        ],
                    view=initial_view,
                    legend=True)
    
    # Select options for the assessment year
    year_input = SelectInput(name='year',
                            display_text="",
                            options=year_options,
                            initial=year,
                            error=year_error,
                            select2_options={'placeholder': 'Select a year'},
                            attributes={'id': 'year',
                                    'form': 'overlay-form'})
            
    # Select options for sample creation
    samples_input = SelectInput(name='samples',
                                display_text="",
                                options=samples_options,
                                initial=None,
                                error=samples_error,
                                select2_options={'placeholder': samples_placeholder},
                                attributes={'id': 'samples'})

    # Button for generating/re-using training and validation samples
    generate_button = Button(name='generate',
                            display_text="Generate Dataset",
                            icon='database',
                            style='secondary',
                            attributes={'id': 'generate'})
    
    # Select options for the remote-sensing layer to be shown on the map
    if year:
        layer_options = [(layer_name, layer_id) for layer_name, layer_id in zip(layer_names, layer_ids) if int(year) >= LAYERS[layer_id]['start'] and int(year) <= LAYERS[layer_id]['end'] and layer_id != 'di']
    layer_input = SelectInput(name='layer',
                            display_text="",
                            options=layer_options,
                            initial=layer,
                            select2_options={'placeholder': 'Pick a type of satellite data'},
                            attributes={'id': 'layer',
                                    'form': 'overlay-form'})
    
    # Text input for the minimum value for the visualisation parameters
    min_input = TextInput(name='min',
                        display_text="",
                        initial=None,
                        placeholder="Min value (e.g. -1 for NDVI)",
                        attributes={'id': 'min',
                                    'title': "Some typical minimum values are visible image = 0, spectral indices = -1, slope = 0"})

    # Text input for the maximum value for the visualisation parameters
    max_input = TextInput(name='max',
                        display_text="",
                        initial=None,
                        placeholder="Max value (e.g. 1 for NDVI)",
                        attributes={'id': 'max',
                                    'title': "Some typical maximum values are visible image = 0.3, spectral indices = 1, slope = 90"})

    # Button to load the image on the map
    load_button = Button(name='load',
                        display_text="Load Image",
                        icon='image',
                        style='secondary',
                        attributes={'id': 'load'})

    # Button to classify the RoI and display the result on the map
    classify_button = Button(name='classify',
                            display_text=f"Classify Ecosystem",
                            icon='gear-wide-connected',
                            style='success',
                            attributes={'id': 'classify',
                                        'title': "Train a machine learning model in Google Earth Engine based upon your labelling and use it to map your chosen ecosystem within the selected assessment period."})

    # Button to display the validation metrics for the classification
    metrics_button = Button(name='metrics',
                            display_text="Show Accuracy",
                            icon='percent',
                            style='secondary',
                            attributes={'id': 'metrics',
                                    'title': "Calculate various performance metrics (such as 'accuracy') based upon your labelling. Metrics are shown separately for the labels which were used to train the model, and those that were reserved solely for validation."})

    # Button to quickly return to the labelling page
    label_button = Button(name='labelling',
                        display_text='Edit Labels',
                        icon='geo',
                        style='secondary',
                        attributes={'title': "Return to the 'Labelling' page and make more ecosystem or background labels to try to improve your ecosystem map, if needed."},
                        href=App.reverse('labelling'))
    
    # Button to export the classification
    export_button = Button(name='export',
                        display_text="Export Map",
                        icon='upload',
                        style='primary',
                        attributes={'id': 'export',
                                    'title': "Export your ecosystem map to Google Cloud Storage. Click again to check the status of the export task, and once finished, download it to your own computer."})

    context = {'map_view': map_view,
            'year_input': year_input,
            'samples_input': samples_input,
            'generate_button': generate_button,
            'layer_input': layer_input,
            'min_input': min_input,
            'max_input': max_input,
            'load_button': load_button,
            'classify_button': classify_button,
            'metrics_button': metrics_button,
            'label_button': label_button,
            'export_button': export_button}

    return App.render(request, 'mapping.html', context)

@controller(name='occurrences', user_workspace=True)
def occurrences(request, user_workspace):
    """
    Controller for the GBIF occurrences page.
    """

    # Initialise the year, occurrences and taxon key
    year = None
    occ_geojson = None
    taxon_key = None
    taxon_name = None
    conf = None

    # Initialise the error messages
    year_error = ""
    taxon_error = ""

    # Update App settings
    update_settings(user_workspace)

    # Make sure to catch any errors to keep the tool running
    try:

        # Check the user input exists
        if not os.path.exists(os.path.join(user_workspace.path, 'user_input.json')):
            year_options = []
            roi_geom = ''
            messages.error(request, "Please complete the user input page before progressing")

        else:

            # Get the user input and RoI
            user_dict = get_user_input(user_workspace.path)
            year_options = [(year, year) for year in user_dict['years']]
            roi_geom = user_dict['roi']

            # Check that there is a RoI to display
            if roi_geom:

                # Calculate the extent of the RoI
                roi_extent = calculate_extent(roi_geom)

                # Construct the default view
                initial_view = MVView(projection='EPSG:4326',
                                    extent=roi_extent,
                                    maxZoom=18,
                                    minZoom=2)
                
                # Add the RoI to the map
                roi_layer = MVLayer(source='GeoJSON',
                                    options=roi_geom,
                                    layer_options={'style': {'ol.style.Style': {'stroke': {'ol.style.Stroke': {'color': 'rgba(0, 0, 255, 1.0)', 'width': 2}}}}},
                                    legend_title="Region of Interest",
                                    legend_extent=roi_extent,
                                    legend_classes=[MVLegendClass('polygon', 'Boundary', fill='rgba(0, 0, 255, 0.0)', stroke='rgba(0, 0, 255, 1.0)')])
                layers = [roi_layer]
            
            # Set the initial features and view of the RoI map (centre on RBG, Kew)
            else:
                layers = []
                initial_view = MVView(projection='EPSG:4326',
                                    center=[-0.295, 51.478],
                                    zoom=15,
                                    maxZoom=18,
                                    minZoom=2)

            # Handle form submission
            if request.POST:

                # Get the year
                year = request.POST.get('year', None)

                # If the user has clicked to look-up the taxon key
                if 'lookup' in request.POST:

                    # Get the user input
                    rank = request.POST.get('rank', None)
                    name = request.POST.get('name', None)
                    
                    # Get the taxon key
                    taxon_key, taxon_name, conf = get_taxon_key(name=name, rank=rank)

                # If the user has clicked to display the occurrences
                elif 'load' in request.POST:

                    # Get the user input
                    taxon_key = request.POST.get('taxon', None)
                    basis = request.POST.get('basis', None)

                    # Validate user inputs
                    if not taxon_key:
                        taxon_error = "Taxon key is required"
                        messages.error(request, "Please fix errors")
                    
                    else:
                        
                        # Get the occurrences
                        occ_geojson = get_gbif_occurrences(user_dict, year, taxon_key, basis)
                        
                        if len(occ_geojson['features']) == 0:
                            messages.error(request, "No occurrences found within the RoI with sufficient coordinate uncertainty and license")
                        else:
                            occ_layer = MVLayer(source='GeoJSON',
                                                options=occ_geojson,
                                                layer_options={'style': {'ol.style.Style': {'image': {'ol.style.Circle': {'fill': {'ol.style.Fill': {'color': 'rgba(255, 0, 0, 1.0)'}}, 'radius': 5}}}}},
                                                legend_title="Occurrences",
                                                legend_extent=calculate_extent(occ_geojson),
                                                legend_classes=[MVLegendClass('point', 'All occurrences', fill='rgba(255, 0, 0, 1.0)')])
                            layers.append(occ_layer)

    # Raise any errors
    except Exception as e:
        messages.error(request, f"Error: '{type(e).__name__}: {e}'")

    # Define the map view for displaying occurrences
    map_view = MapView(height='100%',
                    width='100%',
                    controls=['ZoomSlider', 'FullScreen'],
                    view=initial_view,
                    layers=layers,
                    basemap=[{'OpenStreetMap': {'control_label': 'Default'}},
                            {'ESRI': {'layer': 'World_Imagery', 'control_label': 'Satellite'}}],
                    legend=True)
    
    # Add a dropdown to select the specific assessment period
    year_input = SelectInput(name='year',
                            display_text="",
                            options=year_options,
                            initial=year,
                            error=year_error,
                            select2_options={'placeholder': 'Select a year'},
                            attributes={'form': 'gbif-form',
                                        'id': 'year'})
    
    # Retrieve the input from the taxon key search bar
    name_input = TextInput(name='name',
                        display_text="",
                        initial=None,
                        placeholder="e.g. 'Calluna vulgaris (L.) Hull'",
                        attributes={'form': 'key-form'})
    
    # Retrieve the taxonomic rank
    rank_input = SelectInput(name='rank',
                            display_text="",
                            options=[("Kingdom", 'KINGDOM'),
                                    ("Phylum", 'PHYLUM'),
                                    ("Class", 'CLASS'), 
                                    ("Order", 'ORDER'), 
                                    ("Family", 'FAMILY'), 
                                    ("Genus", 'GENUS'),
                                    ("Species", 'SPECIES'), 
                                    ("Variety", 'VARIETY')],
                            select2_options={'placeholder': 'Select a rank'},
                            attributes={'form': 'key-form'})
    
    # Retrieve the taxon key
    taxon_input = TextInput(name='taxon',
                            display_text=f"{taxon_name} - {conf:0.0f}%" if taxon_name else "",
                            initial=taxon_key if taxon_name else None,
                            placeholder='e.g. 2882482',
                            error=taxon_error,
                            attributes={'form': 'gbif-form'})
    
    # Retrieve the basis of record
    basis_input = SelectInput(name='basis',
                            display_text="",
                            options=[("Fossil specimen", 'FOSSIL_SPECIMEN'), 
                                    ("Human observation", 'HUMAN_OBSERVATION'), 
                                    ("Living specimen", 'LIVING_SPECIMEN'), 
                                    ("Machine observation", 'MACHINE_OBSERVATION'), 
                                    ("Material citation", 'MATERIAL_CITATION'), 
                                    ("Observation", 'OBSERVATION'), 
                                    ("Occurence", 'OCCURRENCE'), 
                                    ("Preserved specimen", 'PRESERVED_SPECIMEN')],
                            select2_options={'placeholder': 'Select an observation type'},
                            attributes={'form': 'gbif-form'})

    # Add a button to look up the taxon key
    key_button = Button(name='lookup',
                        display_text="Look-up Key",
                        icon='key-fill',
                        style='secondary',
                        attributes={'form': 'key-form'},
                        submit=True)

    # Add a button to load the occurrences on the map
    load_button = Button(name='load',
                        display_text="Load Occurrences",
                        icon='binoculars-fill',
                        style='secondary',
                        attributes={'form': 'gbif-form'},
                        submit=True)
    
    # Add a button to display the classification
    display_button = Button(name='display',
                        display_text="Display Classification",
                        icon='map-fill',
                        style='secondary',
                        attributes={'id': 'display',
                                    'form': 'gbif-form'})
    
    # Collate all controls into context
    context = {'year_input': year_input,
            'rank_input': rank_input,
            'name_input': name_input,
            'taxon_input': taxon_input,
            'basis_input': basis_input,
            'map_view': map_view,
            'key_button': key_button,
            'load_button': load_button,
            'display_button': display_button}

    return App.render(request, 'occurrences.html', context)

@controller(name='settings', app_workspace=True, user_workspace=True)
def settings(request, app_workspace, user_workspace):
    """
    Controller for the 'Settings' page.
    """

    # Initialise the default values for each input field
    default_incrs = default_outcrs = default_outformat = default_scale = default_model = default_method = default_spacing = default_reduce = default_folds = None

    # Initialise the errors for displaying above the selector
    incrs_error = outcrs_error = outformat_error = scale_error = model_error = method_error = spacing_error = reduce_error = folds_error = ""

    try:

        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the custom settings dictionary")

        # Get the current custom settings
        default_incrs = settings_dict.get('incrs', None)
        default_outcrs = settings_dict.get('outcrs', None)
        default_outformat = settings_dict.get('outformat', None)
        default_scale = settings_dict.get('scale', None)
        default_model = settings_dict.get('model', None)
        default_method = settings_dict.get('method', None)
        default_spacing = settings_dict.get('spacing', None)
        default_reduce = settings_dict.get('reduce', None)
        default_folds = settings_dict.get('folds', None)

        # Define the minimum selectable map scale based on user permissions
        if has_permission(request, 'high_res_enabled'):
            min_scale = 10
        else:
            min_scale = 100

        # If a form is submitted
        if request.POST:

            # If the custom settings have been changed
            if 'save' in request.POST:

                # Get the new custom settings
                incrs = request.POST.get('incrs', None)
                outcrs = request.POST.get('outcrs', None)
                outformat = request.POST.get('outformat', None)
                scale = request.POST.get('scale', None)
                model = request.POST.get('model', None)
                spacing = request.POST.get('spacing', None)
                reduce = request.POST.get('reduce', None)
                folds = request.POST.get('folds', None)

                # Verify the input CRS
                try:
                    _ = CRS.from_user_input(int(incrs))
                    default_incrs = int(incrs)
                except:
                    incrs_error = "Please input a valid integer EPSG code for the input CRS"
                
                # Verify the output CRS
                try:
                    _ = CRS.from_user_input(int(outcrs))
                    default_outcrs = int(outcrs)
                except:
                    outcrs_error = "Please input a valid integer EPSG code for the output CRS"

                # Verify the output format
                if outformat in ['shp', 'geojson']:
                    default_outformat = outformat
                else:
                    outformat_error = "Invalid output file format"

                # Verify the map scale
                try: 
                    scale = int(scale)
                    if scale >= 10 and scale <= 1000:
                        roi = get_user_input(user_workspace.path, 'roi')
                        if roi is not None:
                            n_pixels = check_area(roi, scale)
                            if n_pixels > 5e7:
                                scale_error = f"There are too many pixels within the chosen Region of Interest (RoI). Please use a smaller RoI, or increase the map scale (recommended value for this RoI: {np.ceil(np.sqrt(calculate_area(roi) / 5e7) / 100) * 100:0.0f})"
                            else:
                                default_scale = scale
                        else:
                            default_scale = scale
                    else:
                        scale_error = "Map scale must be between 10 and 1000"
                except:
                    scale_error = "Map scale should be an integer value"

                # Verify the model choice
                if model in ['RF', 'kNN', 'SVM', 'CART']:
                    default_model = model
                else:
                    model_error = "Invalid model architecture"

                # Verify the method
                if has_permission(request, 'cluster_enabled'):
                    method = request.POST.get('method', None)
                    if method in ['clusters', 'pixels']:
                        default_method = method
                    else:
                        method_error = "Invalid classification method"

                # Verify the spacing factor
                try: 
                    spacing = int(spacing)
                    if spacing >= 1 and spacing <= 100:
                        default_spacing = spacing
                    else:
                        spacing_error = "Spatial distancing factor must be between 1 and 100"
                except:
                    spacing_error = "Spatial distancing factor should be an integer value"

                # Verify the reduction factor
                try:
                    reduce = int(reduce)
                    if reduce >= 1 and reduce <= 100:
                        default_reduce = reduce
                    else:
                        reduce_error = "Reduction operation factor must be between 1 and 100"
                except:
                    reduce_error = "Reduction operation factor should be an integer value"

                # Verify the number of CV folds
                try:
                    folds = int(folds)
                    if folds in [1, 5, 10]:
                        default_folds = folds
                    else:
                        folds_error = "Number of cross-validation folds should be one of 1 (i.e. no CV), 5, 10"
                except:
                    folds_error = "Number of folds should be an integer value"

                # Remove the classification info from the user input if it exists
                user_dict = get_user_input(user_workspace.path, 'input')
                if user_dict is not None:
                    for year in user_dict['years']:
                        if user_dict.get(str(year), None):
                            user_dict.pop(str(year))
                    add_user_input(user_workspace.path, user_dict, 'input')
                
                # Remove the samples if they exist
                user_files = os.listdir(user_workspace.path)
                for file in user_files:
                    if file.startswith('samples'):
                        samples_path = os.path.join(user_workspace.path, file)
                        if os.path.exists(samples_path):
                            os.remove(samples_path)

                # Update the custom settings JSON file
                settings_dict = {'outformat': default_outformat,
                                'incrs': default_incrs,
                                'outcrs': default_outcrs,
                                'scale': default_scale,
                                'model': default_model,
                                'method': default_method,
                                'spacing': default_spacing,
                                'reduce': default_reduce,
                                'folds': default_folds}
                add_user_input(user_workspace.path, settings_dict, 'settings')

            # If the default settings are to be restored
            elif 'restore' in request.POST:

                # Delete the user's custom settings
                if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
                    os.remove(os.path.join(user_workspace.path, 'custom_settings.json'))
                
                # Get the default custom settings
                settings_dict = get_user_input(app_workspace.path, 'settings')
                default_incrs = settings_dict['incrs']
                default_outcrs = settings_dict['outcrs']
                default_outformat = settings_dict['outformat']
                default_scale = settings_dict['scale']
                default_model = settings_dict['model']
                default_method = settings_dict['method']
                default_spacing = settings_dict['spacing']
                default_reduce = settings_dict['reduce']
                default_folds = settings_dict['folds']

    # Raise any errors as a message
    except Exception:
        messages.error(request, f"{traceback.format_exc()}")

    # Select options for the output file format when downloading vector data
    outformat_input = SelectInput(name='outformat',
                                display_text="",
                                options=[("GeoJSON", 'geojson'), ("ESRI Shapefile", 'shp')],
                                initial=default_outformat,
                                error=outformat_error,
                                attributes={'form': 'settings-form'})

    # Text input for the input Coordinate Reference System (CRS) for any uploads
    incrs_input = TextInput(name='incrs',
                            display_text="",
                            initial=default_incrs,
                            error=incrs_error,
                            attributes={'form': 'settings-form'})
    
    # Text input for the output CRS for any uploads
    outcrs_input = TextInput(name='outcrs',
                            display_text="",
                            initial=default_outcrs,
                            error=outcrs_error,
                            attributes={'form': 'settings-form'})
    
    # Range slider for map scale selection
    scale_input = RangeSlider(name='scale',
                            display_text="",
                            min=min_scale,
                            max=1000,
                            initial=default_scale,
                            step=10,
                            error=scale_error,
                            attributes={'form': 'settings-form'})

    # Select options for the machine learning model architecture to use for classification
    model_input = SelectInput(name='model',
                            display_text="",
                            options=[("Random forest (recommended)", 'RF'), ("k-Nearest Neighbour (k-NN)", 'kNN'), ("Support Vector Machine (SVM)", 'SVM'), ("Classification and Regression Trees (CART)", 'CART')],
                            initial=default_model,
                            error=model_error,
                            attributes={'form': 'settings-form'})

    # Select options for applying clustering to training data to remove noise
    method_input = SelectInput(name='method',
                            display_text="",
                            options=[("Classifying individual pixels (recommended)", 'pixels'), ("Classifying SNIC clusters", 'clusters')],
                            initial=default_method,
                            error=method_error,
                            disabled=not has_permission(request, 'cluster_enabled'),
                            attributes={'form': 'settings-form'})

    # Range slider for training data sampling spacing factor
    spacing_input = RangeSlider(name='spacing',
                            display_text="",
                            min=1,
                            max=100,
                            initial=default_spacing,
                            step=1,
                            error=spacing_error,
                            attributes={'form': 'settings-form'})

    # Range slider for scaling factor for reduction operations
    reduce_input = RangeSlider(name='reduce',
                            display_text="",
                            min=1,
                            max=100,
                            initial=default_reduce,
                            step=1,
                            error=reduce_error,
                            attributes={'form': 'settings-form'})

    # Select options for the number of cross-validation folds
    folds_input = SelectInput(name='folds',
                            display_text="",
                            options=[("No cross-validation", 1), ("5-fold cross-validation", 5), ("10-fold cross-validation", 10)],
                            initial=default_folds,
                            error=folds_error,
                            attributes={'form': 'settings-form'})
    
    # Button to restore all default custom settings
    restore_button = Button(name='restore',
                            display_text="Restore Settings",
                            icon='arrow-counterclockwise',
                            style='danger',
                            attributes={'form': 'settings-form',
                                        'title': "Restore all advanced settings to their default values"},
                            submit=True)

    # Button to save the custom settings
    save_button = Button(name='save',
                        display_text="Save Settings",
                        icon='floppy',
                        style='success',
                        attributes={'id': 'save',
                                    'form': 'settings-form',
                                    'title': "Save your custom advanced settings by clicking this button"},
                        submit=True)

    context = {'outformat_input': outformat_input,
            'incrs_input': incrs_input,
            'outcrs_input': outcrs_input,
            'scale_input': scale_input,
            'model_input': model_input,
            'method_input': method_input,
            'spacing_input': spacing_input,
            'reduce_input': reduce_input,
            'folds_input': folds_input,
            'restore_button': restore_button,
            'save_button': save_button}

    return App.render(request, 'settings.html', context)

@controller(name='help')
def help(request):
    """
    Controller for the help page.
    """

    return App.render(request, 'help.html')

@controller(url='input/get-roi/')
def get_roi(request):
    """
    Controller to download the RoI as a GeoJSON.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:

        # Try to get the geometries from the user
        geom = request.POST.get('geom', None)

        if not geom or geom == '""':
            raise ValueError("No Region of Interest (RoI) has been created yet")

        # Check the geometry is in the right format
        geom, _ = check_geom(geom)

        # Update the response data
        response_data.update({'success': True, 'roi': geom})

    # Add an error message to the response data if an exception occurs
    except Exception:
        response_data['error'] = f"{traceback.format_exc()}"

    return JsonResponse(response_data)

@controller(url='labelling/get-labels/', app_workspace=True, user_workspace=True)
def get_labels(request, app_workspace, user_workspace):
    """
    Controller to download the labels as a GeoJSON.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:

        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        incrs = settings_dict.get('incrs', None)
        outcrs = settings_dict.get('outcrs', None)
        outformat = settings_dict.get('outformat', None)
        if incrs is None or outcrs is None or outformat is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Try to get the geometries from the user
        geom = request.POST.get('geom', None)

        if not geom or geom == '""':
            raise ValueError("No labels have been created yet")

        # Check the geometry is in the right format
        geom, _ = check_geom(geom)

        # Update the response data
        response_data.update({'success': True, 'labels': geom})

    # Add an error message to the response data if an exception occurs
    except Exception:
        response_data['error'] = f"{traceback.format_exc()}"

    return JsonResponse(response_data)

@controller(url='labelling/get-labelling-image/', app_workspace=True, user_workspace=True)
def get_labelling_image(request, app_workspace, user_workspace):
    """
    Controller to handle image requests in the 'Labelling' page.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:

        # Try to get the year and layer choice from the user
        year = request.POST.get('year', None)
        layer = request.POST.get('layer', None)
        min_val = request.POST.get('min', None)
        max_val = request.POST.get('max', None)

        if year is None or year == '':
            raise ValueError("Please select a year from the drop-down menu to display the correct image for that assessment period")
        
        if layer is None or layer == '':
            raise ValueError("Please select a layer type from the drop-down menu to display the correct image for that assessment period")
        
        if (min_val is not None and min_val != '') and (max_val is not None and max_val != ''):
            try:
                min_val, max_val = float(min_val), float(max_val)
            except:
                raise ValueError("Please input a integer or decimal value for the min/max values")
        elif (min_val is not None and min_val != '') or (max_val is not None and max_val != ''):
            raise ValueError("Please provide a minimum AND a maximum pixel value to clip the data")
            
        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        scale = settings_dict.get('scale', None)
        reduce = settings_dict.get('reduce', None)
        if scale is None or reduce is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')

        # Check that the user input page has been completed
        if user_dict is None or roi is None:
            raise ValueError("Please complete the 'User Input' page before attempting labelling")

        # Record the window for collecting images for each assessment year
        if user_dict.get(str(year), None) is None:
            user_dict[str(year)] = {}
        
        # Get the window for the assessment year
        window = user_dict[str(year)].get('window', None)

        # Read in the ecosystem and background labels if displaying the dissimilarity index
        if layer == 'di':
            ecosystem = get_user_input(user_workspace.path, 'ecosystem', year)
            background = get_user_input(user_workspace.path, 'background', year)
        else:
            ecosystem = background = None

        # Get the tile URL
        url, new_window, min_val, max_val, warning = get_image_url(roi=roi, 
                                                                year=year, 
                                                                layer=layer,
                                                                scale=scale,
                                                                window=window, 
                                                                min_val=min_val, 
                                                                max_val=max_val,
                                                                reduce=reduce,
                                                                ecosystem=ecosystem,
                                                                background=background,
                                                                tile_scale=4)

        # Save the window
        if window is None:
            user_dict[str(year)]['window'] = new_window
            add_user_input(user_workspace.path, user_dict, 'input')

        # Check if there was sufficient data for the chosen assessment year
        if warning:
            response_data['warning'] = warning

        # Update the response data
        response_data.update({'success': True, 'url': url, 'min': min_val, 'max': max_val})

    # Add an error message to the response data if an exception occurs
    except Exception:
        response_data['error'] = f"{traceback.format_exc()}"

    return JsonResponse(response_data)

@controller(url='mapping/get-samples/', app_workspace=True, user_workspace=True)
def get_samples(request, app_workspace, user_workspace):
    """
    Controller to handle training/validation samples generation in the 'Mapping' page.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:
        
        # Try to get the year and sample generation method from the user
        year = request.POST.get('year', None)
        samples = request.POST.get('samples', None)

        # Check that a year has been selected
        if year is None or year == '':
            raise ValueError("Please select a year from the drop-down menu to produce an ecosystem map that is correct as of the chosen assessment period")

        # Check that the sample generation method was selected
        if samples is None or samples == '':
            raise ValueError("Please choose how the training/validation samples should be generated for this assessment year")
        
        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        scale = settings_dict.get('scale', None)
        model_name = settings_dict.get('model', None)
        method = settings_dict.get('method', None)
        spacing = settings_dict.get('spacing', None)
        reduce = settings_dict.get('reduce', None)
        if scale is None or model_name is None or method is None or spacing is None or reduce is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')

        # Check that the user input page has been completed
        if user_dict is None or roi is None:
            raise ValueError("Please complete the 'User Input' and 'Labelling' pages before attempting mapping")

        # If new samples should be generated
        if int(samples) == int(year):

            # Read in the ecosystem and background labels, and samples if they exist
            ecosystem = get_user_input(user_workspace.path, 'ecosystem', year)
            background = get_user_input(user_workspace.path, 'background', year)
            samples = get_user_input(user_workspace.path, 'samples', year)

            # Don't remake the samples if they exist
            if samples is not None:
                raise ValueError(f"Samples have already been generated for {year}")

            # Check that labels were produced
            if ecosystem is None or background is None:
                raise OSError(f"No ecosystem or background labels were found for {year}")
            
            # Check that the labelling page has been completed for this year
            if user_dict.get(str(year), None) is None:
                raise ValueError("Please display some optical satellite data (e.g. visible bands or spectral indices) to calculate the optimal assessment window")

            # Get the window for this year
            window = user_dict[str(year)].get('window', None)
            if window is None:
                raise ValueError("Please display some optical satellite data (e.g. visible bands or spectral indices) to calculate the optimal assessment window")   

            # Get the samples as a FeatureCollection
            samples_collection = get_samples_collection(year=year, 
                                                        roi=roi, 
                                                        ecosystem=ecosystem, 
                                                        background=background, 
                                                        window=window, 
                                                        scale=scale, 
                                                        spacing=spacing, 
                                                        reduce=reduce,
                                                        tile_scale=4)

            # Persist samples as a GeoJSON
            add_user_input(user_workspace.path, samples_collection, 'samples', year)

            # Point to the samples GeoJSON in the user input
            if user_dict.get(str(year), None) is None:
                user_dict[str(year)] = {}
            user_dict[str(year)]['samples'] = str(year)
            add_user_input(user_workspace.path, user_dict, 'input')

        # If samples should be reused from another year
        elif int(samples) != int(year):

            # Read in the samples for that year
            reused_samples = get_user_input(user_workspace.path, 'samples', samples)

            # Check that the training data source is consistent
            composite_bands = ['R', 'G', 'B', 'NDVI_med', 'NDVI_std', 'EVI_med', 'EVI_std', 'SAVI_med', 'SAVI_std', 'NDMI_med', 'NDMI_std', 'NDWI_med', 'NDBI_med', 'elevation', 'slope']
            samples_bands = list(reused_samples['features'][0]['properties'].keys())
            if (int(year) >= 2017 and not any([band in samples_bands for band in composite_bands])) or (int(year) < 2017 and any([band in samples_bands for band in composite_bands])):

                # Point to the samples GeoJSON in the user input
                if user_dict.get(str(year), None) is None:
                    user_dict[str(year)] = {}
                user_dict[str(year)]['samples'] = str(samples)
                add_user_input(user_workspace.path, user_dict, 'input')

            else:
                raise ValueError("Samples generated for a year between 1982-2016 or 2017-2025 can only be reused within that same period")

        # Update the response data
        response_data.update({'success': True})

    # Add an error message to the response data if an exception occurs
    except Exception:
        response_data['error'] = f"{traceback.format_exc()}"

    return JsonResponse(response_data)

@controller(url='mapping/get-classification/', app_workspace=True, user_workspace=True)
def get_classification(request, app_workspace, user_workspace):
    """
    Controller to handle classification requests in the 'Mapping' page.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:
        
        # Try to get the year from the user
        year = request.POST.get('year', None)

        # Check that a year has been selected
        if year is None or year == '':
            raise ValueError("Please select a year from the drop-down menu to produce an ecosystem map that is correct as of the chosen assessment period")
        
        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        scale = settings_dict.get('scale', None)
        model_name = settings_dict.get('model', None)
        method = settings_dict.get('method', None)
        reduce = settings_dict.get('reduce', None)
        folds = settings_dict.get('folds', None)
        if scale is None or model_name is None or method is None or reduce is None or folds is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')

        # Check that the user input page has been completed
        if user_dict is None or roi is None:
            raise ValueError("Please complete the 'User Input' and 'Labelling' pages before attempting mapping")

        # Check that the labelling page has been completed for this year
        if user_dict.get(str(year), None) is None:
            raise ValueError("Please complete the 'Labelling' page before attempting mapping")
        
        # Get the samples for this year
        samples_year = user_dict[str(year)].get('samples', None)
        if samples_year is None:
            raise ValueError("Please generate your training and validation dataset before attempting mapping")
        samples = get_user_input(user_workspace.path, 'samples', samples_year)

        # Check to see if the classification has already been made
        prob_url = user_dict[str(year)].get('prob_url', None)
        class_url = user_dict[str(year)].get('class_url', None)
        if prob_url is None and class_url is None:

            # Get the window for the assessment year
            window = user_dict[str(year)].get('window', None)
            if window is None:
                raise ValueError("Please load an image at least once to calculate the optimal assessment window")

            # Get the tile URL for the probability map and classification
            prob_url, class_url = get_classification_url(roi=roi,
                                                        samples=samples,
                                                        scale=scale,
                                                        model_name=model_name,
                                                        method=method,
                                                        year=year,
                                                        window=window,
                                                        reduce=reduce,
                                                        n_folds=folds,
                                                        tile_scale=4)

            # Persist the classification url to the user input
            user_dict[str(year)]['prob_url'] = prob_url
            user_dict[str(year)]['class_url'] = class_url
            add_user_input(user_workspace.path, user_dict, 'input')

        # Update the response data
        response_data.update({'success': True, 'prob_url': prob_url, 'class_url': class_url})

    # Add an error message to the response data if an exception occurs
    except Exception:
        response_data['error'] = f"{traceback.format_exc()}"

    return JsonResponse(response_data)

@controller(url='mapping/get-classification-image/', app_workspace=True, user_workspace=True)
def get_classification_image(request, app_workspace, user_workspace):
    """
    Controller to handle image requests in the 'Mapping' page.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:

        # Try to get the layer choice from the user
        year = request.POST.get('year', None)
        layer = request.POST.get('layer', None)
        min_val = request.POST.get('min', None)
        max_val = request.POST.get('max', None)

        if year is None or year == '':
            raise ValueError("Please select a year from the drop-down menu to display the correct image for that assessment period")
        
        if layer is None or layer == '':
            raise ValueError("Please select a layer type from the drop-down menu to display the correct image for that assessment period")

        if (min_val is not None and min_val != '') and (max_val is not None and max_val != ''):
            try:
                min_val, max_val = float(min_val), float(max_val)
            except:
                raise ValueError("Please input a integer or decimal value for the min/max values")
        elif (min_val is not None and min_val != '') or (max_val is not None and max_val != ''):
            raise ValueError("Please provide a minimum AND a maximum pixel value to clip the data")
        
        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        scale = settings_dict.get('scale', None)
        reduce = settings_dict.get('reduce', None)
        if scale is None or reduce is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')

        # Check that the user input page has been completed
        if user_dict is None or roi is None:
            raise ValueError("Please complete the 'User Input' and 'Labelling' pages before attempting mapping")

        # Record the window for collecting images for each assessment year
        if user_dict.get(str(year), None) is None:
            user_dict[str(year)] = {}
        
        # Get the window for the assessment year
        window = user_dict[str(year)].get('window', None)

        # Get the tile URL
        url, new_window, min_val, max_val, warning = get_image_url(roi=roi, 
                                                                year=year, 
                                                                layer=layer,
                                                                scale=scale,
                                                                window=window, 
                                                                min_val=min_val, 
                                                                max_val=max_val,
                                                                reduce=reduce,
                                                                tile_scale=4)

        # Save the window
        if window is None:
            user_dict[str(year)]['window'] = new_window
            add_user_input(user_workspace.path, user_dict, 'input')

        # Check if there was sufficient data for the chosen assessment year
        if warning:
            response_data['warning'] = warning

        # Update the response data
        response_data.update({'success': True, 'url': url, 'min': min_val, 'max': max_val})

    # Add an error message to the response data if an exception occurs
    except Exception:
        response_data['error'] = f"{traceback.format_exc()}"

    return JsonResponse(response_data)

@controller(url='mapping/get-metrics/', app_workspace=True, user_workspace=True)
def get_metrics(request, app_workspace, user_workspace):
    """
    Controller to display the metrics in the classification page.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:

        # Try to get the layer choice from the user
        year = request.POST.get('year', None)

        if year is None or year == '':
            raise ValueError("Please select a year from the drop-down menu to display the correct image for that assessment period")
        
        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        scale = settings_dict.get('scale', None)
        model_name = settings_dict.get('model', None)
        method = settings_dict.get('method', None)
        reduce = settings_dict.get('reduce', None)
        folds = settings_dict.get('folds', None)
        if scale is None or model_name is None or method is None or reduce is None or folds is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')

        # Check that the user input page has been completed
        if user_dict is None or roi is None:
            raise ValueError("Please complete the 'User Input' and 'Labelling' pages before attempting mapping")

        # Check that the labelling page has been completed for this year
        if user_dict.get(str(year), None) is None:
            raise ValueError("Please complete the 'Labelling' page before attempting mapping")
        
        # Get the samples for this year
        samples_year = user_dict[str(year)].get('samples', None)
        if samples_year is None:
            raise ValueError("Please generate your training and validation dataset before attempting mapping")
        samples = get_user_input(user_workspace.path, 'samples', samples_year)

        # Get the window for the assessment year
        window = user_dict[str(year)].get('window', None)
        if window is None:
            raise ValueError("Please load an image at least once to calculate the optimal assessment window")

        # Get the tile URL
        metrics_str = generate_metrics(roi=roi,
                                    samples=samples,
                                    scale=scale,
                                    model_name=model_name,
                                    method=method,
                                    year=year,
                                    window=window,
                                    reduce=reduce,
                                    n_folds=folds,
                                    tile_scale=4)

        # Update the response data
        response_data.update({'success': True, 'metrics': metrics_str})

    # Add an error message to the response data if an exception occurs
    except Exception:
        response_data['error'] = f"{traceback.format_exc()}"

    return JsonResponse(response_data)

@controller(url='mapping/get-download/', app_workspace=True, user_workspace=True)
def get_download(request, app_workspace, user_workspace):
    """
    Controller to get the export status or download file path of the classification.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    # Disable the export functionality by default
    is_export_enabled = False

    try:

        # Check the user permissions to see if the export button should be enabled
        is_export_enabled = has_permission(request, 'export_enabled')
        if not is_export_enabled:
            raise PermissionError("Due to GEE usage limitations, only select users are able to export maps to Google Cloud Storage in this deployed version. Export permission can be granted on a case-by-case basis by contacting Daniel Le Corre (D.LeCorre@kew.org), or you can install the EcoCAT Mapping Tool locally (see https://github.com/dlecorre387/EcoCAT-Mapping-Tool) and use a personal GEE cloud project.")
            
        # Try to get the year choice from the user
        year = request.POST.get('year', None)

        # Check that the year has been provided
        if year is None or year == '':
            raise ValueError("Please select a year from the drop-down menu to display the correct image for that assessment period")

        # Get the user's custom settings if they exist
        if os.path.exists(os.path.join(user_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(user_workspace.path, 'settings')
        elif os.path.exists(os.path.join(app_workspace.path, 'custom_settings.json')):
            settings_dict = get_user_input(app_workspace.path, 'settings')
        else:
            raise OSError("Could not open the settings dictionary")
        
        # Get the current custom settings
        scale = settings_dict.get('scale', None)
        model_name = settings_dict.get('model', None)
        method = settings_dict.get('method', None)
        reduce = settings_dict.get('reduce', None)
        folds = settings_dict.get('folds', None)
        if scale is None or model_name is None or method is None or reduce is None or folds is None:
            raise ValueError("Could not retrieve all values from the custom settings dictionary")

        # Get the user input as a dictionary if it exists
        user_dict = get_user_input(user_workspace.path, 'input')

        # Get the RoI as a GeoJSON if it exists
        roi = get_user_input(user_workspace.path, 'roi')

        # Check that the user input page has been completed
        if user_dict is None or roi is None:
            raise ValueError("Please complete the 'User Input' and 'Labelling' pages before attempting mapping")

        # Check that the labelling page has been completed for this year
        if user_dict.get(str(year), None) is None:
            raise ValueError("Please complete the 'Labelling' page before attempting mapping")
        
        # Get the samples for this year
        samples_year = user_dict[str(year)].get('samples', None)
        if samples_year is None:
            raise ValueError("Please generate your training and validation dataset before attempting mapping")
        samples = get_user_input(user_workspace.path, 'samples', samples_year)

        # Check if the ecosystem has been mapped yet
        if user_dict[str(year)].get('prob_url', None) is None or user_dict[str(year)].get('class_url', None) is None:
            raise ValueError("Please click 'Classify RoI' to map the ecosystem and check that it is valid before exporting")

        # Get the window for the assessment year
        window = user_dict[str(year)].get('window', None)
        if window is None:
            raise ValueError("Please load an image at least once to calculate the optimal assessment window")
        
        # Check if an export task has already been submitted
        if user_dict[str(year)].get('task', None) is not None:

            # Get the current status of the task
            export_url = None
            state, error_message = get_task_status(user_dict[str(year)])

            # Inform the user if the export failed, is pending, or is running
            if state == 'FAILED':
                warning = f"Export for {year} failed. Error: {error_message}"
            elif state == 'PENDING':
                warning = f"Export for {year} is currently pending. Please wait..."
            elif state == 'RUNNING':
                warning = f"Export for {year} is currently running. Please wait..."

            # If the export has completed, return the download URL
            elif state == 'SUCCEEDED':

                # Get the file name from the user input
                file_name = user_dict[str(year)]['task']['file_name']

                # Combine with the URL for the EcoCAT classifications GCP bucket
                export_url = os.path.join('https://storage.cloud.google.com/ecocat-classifications/', file_name + '.tif')
                
                # Inform the user that the export has finished
                warning = f"Export for {year} has finished. Downloading...\nCopy this URL to download the ecosystem map in future: {export_url}"

        # Otherwise, submit an export task
        else:

            # Export the classification
            task, file_name = export_classification(request.user,
                                                    roi=roi,
                                                    samples=samples,
                                                    scale=scale,
                                                    model_name=model_name,
                                                    method=method,
                                                    year=year,
                                                    window=window,
                                                    reduce=reduce,
                                                    n_folds=folds,
                                                    tile_scale=4)

            # Get the task operation name
            operation_name = task.status()['name']

            # Add the task to the user input
            user_dict[str(year)]['task'] = {'operation_name': operation_name, 'file_name': file_name}
            add_user_input(user_workspace.path, user_dict, 'input')

            # Inform the user that the export task has been submitted
            warning = f'''Export for {year} has started. Click the 'Export Map' button again to check the status, or once the export has finished, to download the result as a GeoTiff.
            \nThis process could take between 5-30 mins depending on the size of your RoI, the resolution of the mapping, and the number of concurrent users.
            \nPlease wait for the export to finish/fail before changing any of the input in the 'User Input' or 'Labelling' pages as this will wipe the export information to allow for new ones, meaning you will not be able to access the initial export.'''
            export_url = None

            # Update the response data
            response_data.update({'success': True, 'url': export_url, 'warning': warning})
            
    # Add an error message to the response data if an exception occurs
    except Exception:
        response_data['error'] = f"{traceback.format_exc()}"

    return JsonResponse(response_data)

@controller(url='occurrences/get-occurrences-image/', user_workspace=True)
def get_occurrences_image(request, user_workspace):
    """
    Controller to handle image collection requests in the occurrences page.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:

        # Try to get the year choice from the user
        year = request.POST.get('year', None)

        if year is None or year == '':
            raise ValueError("Please select a year from the drop-down menu to display the correct image for that assessment period")
        
        # Get the tile URL
        url, _, _, _ = get_image_url(user_workspace=user_workspace, year=year, layer='visible', min_val=None, max_val=None)

        # Update the response data
        response_data.update({'success': True, 'url': url})

    # Add an error message to the response data if an exception occurs
    except Exception as e:
        response_data['error'] = f"Error ({type(e).__name__}): {e}"

    return JsonResponse(response_data)

@controller(url='occurrences/display-classification/', user_workspace=True)
def display_classification(request, user_workspace):
    """
    Controller to get the existing classification URL.
    """

    # Initialize the response data
    response_data = {'success': False}
    
    # Check for a POST request
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    try:

        # Try to get the year choice from the user
        year = request.POST.get('year', None)

        if year is None or year == '':
            raise ValueError("Please select a year from the drop-down menu to display the correct classification for that assessment period")

        # Try to get the classification url from the user input
        url = get_user_input(db_directory=user_workspace.path)[str(year)].get('class_url', None)

        # Check that the url exists
        if url is None or url == '':
            raise KeyError("Please generate an ecosystem map for this assessment period in the 'Classification' page before attempting to display it here")

        # Update the response data
        response_data.update({'success': True, 'url': url})

    # Add an error message to the response data if an exception occurs
    except Exception as e:
        response_data['error'] = f"Error ({type(e).__name__}): {e}"

    return JsonResponse(response_data)