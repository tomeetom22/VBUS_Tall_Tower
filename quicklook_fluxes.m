% Tall tower flux and radiation quicklook. Edit the inclusive UTC dates.
startDate = datetime(2026, 11, 24);
endDate   = datetime(2026, 12, 1);
matFolder = '/Users/tomw/Documents/VBUS/UTESpac-master/siteTallTowerConverted/output30';
csvFolder = '/Users/tomw/Documents/VBUS/UTESpac-master/siteTallTowerConverted';
filePattern = '*LPF_LinDet_*.mat';
height = '17.5m';

% Select planar-fit, WPL-corrected fluxes by header, not column number.
fields = {'LHflux', 'Hflux', 'CO2flux'};
names = {'HumidityFlux_withO2Corr_WPL_PF', "KinHeatFlux_Tson'wPF'", ...
    "KinCO2Flux_WPL,wPF'CO2'"};
times = repmat({datetime.empty(0, 1)}, 1, 3);
values = cell(1, 3);
assert(endDate >= startDate, 'endDate must be on or after startDate.');
startDate = dateshift(startDate, 'start', 'day');
endDate = dateshift(endDate, 'start', 'day');
files = dir(fullfile(matFolder, filePattern));
for day = startDate:days(1):endDate
    if ~any(contains({files.name}, datestr(day, 'yyyy_mm_dd')))
        warning('No processed flux MAT file for %s.', datestr(day, 'yyyy-mm-dd'));
    end
end
for i = 1:numel(files)
    dateText = regexp(files(i).name, '\d{4}_\d{2}_\d{2}(?=\.mat$)', 'match', 'once');
    if isempty(dateText), continue; end
    fileDate = datetime(dateText, 'InputFormat', 'yyyy_MM_dd');
    if fileDate < startDate || fileDate > endDate, continue; end
    data = load(fullfile(files(i).folder, files(i).name), 'output');
    for j = 1:numel(fields)
        field = fields{j};
        if ~isfield(data.output, field) || ~isfield(data.output, [field 'Header'])
            warning('%s missing from %s', field, files(i).name);
            continue
        end
        header = string(data.output.([field 'Header']));
        col = find(startsWith(header, height) & contains(header, names{j}));
        if numel(col) ~= 1
            warning('Cannot uniquely find %s %s in %s', height, names{j}, files(i).name);
            continue
        end
        matrix = data.output.(field);
        t = datetime(matrix(:, 1), 'ConvertFrom', 'datenum');
        v = matrix(:, col);
        if j == 2
            % Hflux stores kinematic sonic heat flux. Convert to W/m^2
            % using UTESpac's air density and specific heat (J/kg/K).
            rhoCol = find(contains(header, 'Density [kg'));
            cpCol = find(contains(header, 'Specific_Heat'));
            assert(isscalar(rhoCol) && isscalar(cpCol), 'Hflux density or heat capacity missing.');
            v = v .* matrix(:, rhoCol) .* matrix(:, cpCol);
        end
        keep = t >= startDate & t < endDate + days(1);
        times{j} = [times{j}; t(keep)]; %#ok<AGROW>
        values{j} = [values{j}; v(keep)]; %#ok<AGROW>
    end
end

% CNR4 was excluded from this UTESpac run. Read the converted CSVs instead.
% Each daily file may begin partway through the previous calendar day.
radTime = datetime.empty(0, 1);
netRadiation = [];
radFiles = dir(fullfile(csvFolder, 'CNR4_0p1Hz_*.csv'));
for i = 1:numel(radFiles)
    dateText = regexp(radFiles(i).name, '\d{4}_\d{2}_\d{2}', 'match', 'once');
    if isempty(dateText), continue; end
    fileDate = datetime(dateText, 'InputFormat', 'yyyy_MM_dd');
    if fileDate < startDate - days(1) || fileDate > endDate, continue; end
    % Converted files use year, day of year, HHMM, seconds, then data.
    raw = readmatrix(fullfile(radFiles(i).folder, radFiles(i).name));
    t = datetime(raw(:, 1), 1, 1) + days(raw(:, 2) - 1) + ...
        hours(floor(raw(:, 3) / 100)) + minutes(mod(raw(:, 3), 100)) + seconds(raw(:, 4));
    keep = t >= startDate & t < endDate + days(1);
    radTime = [radTime; t(keep)]; %#ok<AGROW>
    netRadiation = [netRadiation; raw(keep, 17)]; %#ok<AGROW> % NetRadiation, W/m^2
end

figure;
layout = tiledlayout(4, 1);
labels = {'Latent heat (W/m^2)', 'Sensible heat (W/m^2)', ...
    'CO_2 flux (kg/m^2/s)', 'Net radiation (W/m^2)'};
for j = 1:4
    ax = nexttile;
    if j < 4
        [t, order] = sort(times{j});
        if isempty(t)
            warning('No %s data in the selected range.', fields{j});
            plot([startDate; endDate + days(1)], [NaN; NaN]);
        else
            plot(t, values{j}(order));
        end
    else
        [t, order] = sort(radTime);
        if isempty(t)
            warning('No net radiation data in the selected range.');
            plot([startDate; endDate + days(1)], [NaN; NaN]);
        else
            plot(t, netRadiation(order));
        end
    end
    ylabel(labels{j});
    xlim([startDate, endDate + days(1)]);
    grid on;
end
xlabel(layout, 'Time (UTC)');
title(layout, sprintf('%s tower quicklook', height));
