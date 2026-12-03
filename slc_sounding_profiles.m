%% Salt Lake City radiosonde profiles (University of Wyoming station 72572)
% Adapted from the Wyoming CSV downloader supplied by the user, credited to
% Gayathri Balachandran, Amrita Vishwa Vidyapeetham. This adaptation adds
% date prompts, plots, unit checks, station elevation, caching, and retries.
% Run this script, then enter an inclusive date range and UTC launch hours.
% Requires MATLAB R2016b or newer; no additional toolboxes are required.
% Humidity means relative humidity (%). Height is geopotential height above
% the reported station elevation (approximately meters above ground).
% Current service: https://weather.uwyo.edu/wsgi/sounding
% Raw HTML and processed CSV files are cached beside this script in
% sounding_72572_data. Delete a cached HTML file to download it again.
% Successful profiles are also left in the workspace variable "profiles".

station = '72572';                  %SLC Airport station
maxHeight = 2000;                    % meters above ground
endpoint = 'https://weather.uwyo.edu/wsgi/sounding';

fprintf('\nSalt Lake City radiosondes: station %s\n', station);
fprintf('Dates and launch hours refer to UTC, not Salt Lake City local time.\n');
startDate = askDate('Start date (YYYY-MM-DD): ');
endDate = askDate('End date   (YYYY-MM-DD; Enter = start date): ', startDate);
while endDate < startDate
    fprintf('End date must be on or after the start date.\n');
    endDate = askDate('End date (YYYY-MM-DD): ');
end

launchHours = [];
while isempty(launchHours)
    answer = strtrim(input('UTC launch hours [0 12] (Enter = both): ', 's'));
    if isempty(answer)
        launchHours = [0 12];
    else
        answer = regexprep(answer, '[\[\],;]', ' ');
        tokens = regexp(strtrim(answer), '\s+', 'split');
        values = str2double(tokens);
        if all(isfinite(values)) && all(values == fix(values)) && ...
                all(values >= 0 & values <= 23)
            launchHours = unique(values);
        else
            fprintf('Enter integer UTC hours from 0 through 23, e.g. 0 12.\n');
        end
    end
end

scriptDir = fileparts(mfilename('fullpath'));
if isempty(scriptDir), scriptDir = pwd; end
dataDir = fullfile(scriptDir, 'sounding_72572_data');
if ~exist(dataDir, 'dir'), mkdir(dataDir); end
options = weboptions('ContentType', 'text', 'Timeout', 60);
retryDelays = [5 15 30 60];          % seconds; five attempts in total
requestGap = 3;                     % minimum gap after every HTTP attempt
profiles = struct('timeUTC', {}, 'stationElevation_m', {}, ...
    'data', {}, 'url', {});
nRequested = 0;
stopDownloads = false;

% Retain the supplied downloader's year/month/day/launch-hour structure.
yearsToDownload = year(startDate):year(endDate);
for i = 1:numel(yearsToDownload)
    for j = 1:12
        monthStart = datetime(yearsToDownload(i), j, 1, 'TimeZone', 'UTC');
        monthEnd = monthStart + calmonths(1) - caldays(1);
        if monthEnd < startDate || monthStart > endDate, continue; end
        Ndays = eomday(yearsToDownload(i), j);
        for r = 1:Ndays
            profileDate = datetime(yearsToDownload(i), j, r, 'TimeZone', 'UTC');
            if profileDate < startDate || profileDate > endDate, continue; end
            for hh = launchHours
                nRequested = nRequested + 1;
                timeUTC = profileDate + hours(hh);
                timeUTC.Format = 'yyyy-MM-dd HH:mm';
                tag = char(datetime(timeUTC, 'Format', 'yyyyMMdd_HH'));
                % Use the supplied script's URL format (+ separates date and time).
                dt_str = sprintf('%04d-%02d-%02d+%02d:00:00', ...
                    yearsToDownload(i), j, r, hh);
                url = sprintf('%s?datetime=%s&id=%s&src=UNKNOWN&type=TEXT:LIST', ...
                    endpoint, dt_str, station);
                rawFile = fullfile(dataDir, ['72572_' tag '.html']);
                fprintf('Reading %s UTC ... ', char(timeUTC));
                try
                    if exist(rawFile, 'file')
                        html = fileread(rawFile);
                    else
                        html = downloadWithRetry(url, options, retryDelays, requestGap);
                    end
                    [data, elevation, fullTable] = parseSounding(html, maxHeight);
                    if ~exist(rawFile, 'file')
                        fid = fopen(rawFile, 'w');
                        if fid < 0, error('Cannot write %s.', rawFile); end
                        cleanup = onCleanup(@() fclose(fid));
                        fprintf(fid, '%s', html);
                        clear cleanup
                    end
                    writetable(data, fullfile(dataDir, ['72572_' tag '.csv']));
                    writetable(fullTable, fullfile(dataDir, ['72572_' tag '_full.csv']));
                    k = numel(profiles) + 1;
                    profiles(k).timeUTC = timeUTC;
                    profiles(k).stationElevation_m = elevation;
                    profiles(k).data = data;
                    profiles(k).url = url;
                    fprintf('%d levels in 0-%d m AGL.\n', height(data), maxHeight);
                catch ME
                    fprintf('skipped.\n');
                    warning('Soundings:Skipped', '%s UTC: %s', char(timeUTC), ME.message);
                    fprintf('Request URL: %s\n', url);
                    if strcmp(ME.identifier, 'Soundings:ServiceUnavailable')
                        warning('Soundings:Stopping', ['Wyoming is still unavailable after retries. ' ...
                            'Stopping this batch to avoid repeated requests. ' ...
                            'Rerun later; successful downloads are cached.']);
                        stopDownloads = true;
                        break
                    end
                end
            end
            if stopDownloads, break; end
        end
        if stopDownloads, break; end
    end
    if stopDownloads, break; end
end

if isempty(profiles)
    error('Soundings:NoData', ['No usable profiles were retrieved. See the specific ' ...
        'download warnings above. HTTP 503 means the service refused the request; ' ...
        'it does not establish that the requested sounding is missing. ' ...
        'Try again later, or use previously downloaded HTML files in: %s'], dataDir);
end

fig = figure('Color', 'w', 'Name', 'Salt Lake City sounding profiles', ...
    'Position', [50 100 1600 650]);
ax = gobjects(1, 4);
panelTitles = {'(a) Potential temperature', '(b) Relative humidity', ...
    '(c) Wind speed', '(d) Wind direction'};
xLabels = {'Potential temperature (K)', 'Relative humidity (%)', ...
    'Wind speed (m s^{-1})', 'Wind direction (degrees from true north)'};
for panel = 1:4
    ax(panel) = subplot(1, 4, panel);
    hold(ax(panel), 'on');
    grid(ax(panel), 'on');
    box(ax(panel), 'on');
    ylim(ax(panel), [0 maxHeight]);
    xlabel(ax(panel), xLabels{panel});
    ylabel(ax(panel), 'Height above ground (m)');
    title(ax(panel), panelTitles{panel});
end
colors = lines(numel(profiles));
styles = {'-', '--', ':', '-.'};
directionSymbols = {'o', 's', '^', 'd', 'v', '>', '<', 'p', 'h'};
for k = 1:numel(profiles)
    d = profiles(k).data;
    values = {d.PotentialTemperature_K, d.RelativeHumidity_pct, d.WindSpeed_ms};
    label = [char(profiles(k).timeUTC) ' UTC'];
    style = styles{mod(floor((k-1)/7), numel(styles)) + 1};
    for panel = 1:3
        % Keep NaNs to leave gaps wherever a measurement is missing.
        plot(ax(panel), values{panel}, d.HeightAGL_m, ...
            'Color', colors(k, :), 'LineStyle', style, 'LineWidth', 1.3, ...
            'Marker', '.', 'MarkerSize', 4, 'DisplayName', label);
    end
    % Direction wraps at north (0/360 degrees), so use symbols only.
    symbol = directionSymbols{mod(k-1, numel(directionSymbols)) + 1};
    plot(ax(4), d.WindDirection_deg, d.HeightAGL_m, ...
        'Color', colors(k, :), 'LineStyle', 'none', 'Marker', symbol, ...
        'MarkerSize', 3, 'DisplayName', label);
end
xlim(ax(2), [0 100]);
xlim(ax(4), [0 360]);
set(ax(4), 'XTick', [0 90 180 270 360], ...
    'XTickLabel', {'0 (N)', '90 (E)', '180 (S)', '270 (W)', '360 (N)'});
linkaxes(ax, 'y');
legend(ax(4), 'show', 'Location', 'eastoutside', 'Interpreter', 'none');
if exist('sgtitle', 'file')
    sgtitle(sprintf('Salt Lake City (72572) | %s to %s | UTC', ...
        char(datetime(startDate, 'Format', 'yyyy-MM-dd')), ...
        char(datetime(endDate, 'Format', 'yyyy-MM-dd'))));
end
% Save the complete figure at 300 dpi using the requested UTC date range.
figureDir = fullfile(scriptDir, 'sounding_72572_figures');
if ~exist(figureDir, 'dir'), mkdir(figureDir); end
pngName = sprintf('SLC_72572_%s_to_%s.png', ...
    char(datetime(startDate, 'Format', 'yyyy-MM-dd')), ...
    char(datetime(endDate, 'Format', 'yyyy-MM-dd')));
pngFile = fullfile(figureDir, pngName);
drawnow;
set(fig, 'PaperPositionMode', 'auto');
print(fig, pngFile, '-dpng', '-r300');
fprintf('Figure saved to:\n%s\n', pngFile);
fprintf('\nPlotted %d of %d requested soundings.\nData saved in:\n%s\n', ...
    numel(profiles), nRequested, dataDir);

%% Local functions
function html = downloadWithRetry(url, options, delays, requestGap)
    nAttempts = numel(delays)+1;
    for attempt = 1:nAttempts
        try
            html = webread(url, options);
        catch ME
            % MATLAB versions differ in how HTTP errors are identified.
            description = [ME.identifier ' ' ME.message];
            transient = ~isempty(regexpi(description, ...
                'HTTP(408|429|500|502|503|504)|\b(408|429|500|502|503|504)\b|timeout|timed out|connection reset', ...
                'once'));
            pause(requestGap);      % also throttle unsuccessful requests
            if ~transient
                rethrow(ME)
            end
            if attempt == nAttempts
                failure = MException('Soundings:ServiceUnavailable', ...
                    ['Download failed after %d attempts. Last server/network error: %s. ' ...
                    'Try the request URL in a browser to check access from this computer.'], ...
                    nAttempts, ME.message);
                failure = addCause(failure, ME);
                throw(failure)
            end
            fprintf('\nTemporary server/network failure (attempt %d/%d). Retrying in %d seconds...\n', ...
                attempt, nAttempts, delays(attempt));
            pause(delays(attempt));
            continue
        end
        pause(requestGap);
        return
    end
end

function d = askDate(prompt, defaultDate)
    while true
        s = strtrim(input(prompt, 's'));
        if isempty(s) && nargin > 1
            d = defaultDate;
            return
        end
        try
            if isempty(regexp(s, '^\d{4}-\d{2}-\d{2}$', 'once'))
                error('Use YYYY-MM-DD.');
            end
            d = datetime(s, 'InputFormat', 'yyyy-MM-dd', 'TimeZone', 'UTC');
            if isnat(d) || ~strcmp(char(datetime(d, 'Format', 'yyyy-MM-dd')), s)
                error('Invalid calendar date.');
            end
            return
        catch
            fprintf('Enter a valid calendar date in YYYY-MM-DD format.\n');
        end
    end
end

function [data, elevation, fullTable] = parseSounding(html, maxHeight)
    blocks = regexp(html, '(?is)<pre[^>]*>(.*?)</pre>', 'tokens');
    block = '';
    for b = 1:numel(blocks)
        if ~isempty(regexp(blocks{b}{1}, 'PRES\s+HGHT\s+TEMP', 'once'))
            block = blocks{b}{1};
            break
        end
    end
    if isempty(block)
        error('No sounding table returned (data may be unavailable).');
    end
    rows = regexp(block, '\r\n|\n|\r', 'split');
    headerRow = find(~cellfun('isempty', ...
        regexp(rows, '^\s*PRES\s+HGHT\s+TEMP', 'once')), 1);
    header = rows{headerRow};
    names = regexp(strtrim(header), '\s+', 'split');
    ends = regexp(header, '\S+', 'end');
    starts = [1 ends(1:end-1)+1];
    units = regexp(strtrim(rows{headerRow+1}), '\s+', 'split');
    if numel(units) ~= numel(names)
        error('Unrecognized sounding units row.');
    end
    % Fixed-width parsing preserves empty fields, unlike splitting on spaces.
    raw = nan(numel(rows), numel(names));
    n = 0;
    for r = headerRow+2:numel(rows)
        line = rows{r};
        if isempty(regexp(line, '^\s*\d+(\.\d+)?\s', 'once')), continue; end
        line = [line repmat(' ', 1, max(0, ends(end)-numel(line)))]; %#ok<AGROW>
        n = n+1;
        for c = 1:numel(names)
            raw(n,c) = str2double(strtrim(line(starts(c):ends(c))));
        end
    end
    raw = raw(1:n, :);
    if n == 0, error('Sounding table contains no numeric levels.'); end
    % Preserve all downloaded columns and levels, as in the supplied script.
    % Column names follow the actual header (SPED for m/s on today's service).
    fullTable = array2table(raw, 'VariableNames', names);
    p = getColumn(raw, names, 'PRES');
    z = getColumn(raw, names, 'HGHT');
    t = getColumn(raw, names, 'TEMP');
    rh = getColumn(raw, names, 'RELH');
    direction = getColumn(raw, names, 'DRCT');
    windName = 'SPED';
    if ~any(strcmp(names, windName)), windName = 'SKNT'; end
    wind = getColumn(raw, names, windName);
    heightUnit = units{find(strcmp(names, 'HGHT'), 1)};
    windUnit = units{find(strcmp(names, windName), 1)};
    if strcmpi(heightUnit, 'ft')
        z = z*0.3048;
    elseif ~strcmpi(heightUnit, 'm')
        error('Unexpected height units: %s.', heightUnit);
    end
    if any(strcmpi(windUnit, {'knot', 'knots', 'kt'}))
        wind = wind*0.514444444;
    elseif ~strcmpi(windUnit, 'm/s')
        error('Unexpected wind units: %s.', windUnit);
    end
    p(p <= 0 | p > 1100) = NaN;
    z(z < -1000 | z > 60000) = NaN;
    t(t < -150 | t > 70) = NaN;
    rh(rh < 0 | rh > 100) = NaN;
    wind(wind < 0 | wind > 200) = NaN;
    % Meteorological direction: the bearing the wind blows FROM.
    % Direction is undefined for a calm wind.
    direction(direction < 0 | direction > 360 | wind == 0) = NaN;
    text = regexprep(html, '<[^>]*>', ' ');
    match = regexp(text, 'Station [Ee]levation\s*:?\s*([-+]?\d+(?:\.\d+)?)', ...
        'tokens', 'once');
    if isempty(match)
        error('Station elevation was not found; cannot establish height AGL.');
    end
    elevation = str2double(match{1}); % station metadata reports meters
    zAGL = z-elevation;
    % Dry potential temperature, reference pressure 1000 hPa.
    theta = (t+273.15).*(1000./p).^(287.05/1004.0);
    keep = isfinite(zAGL) & zAGL >= 0 & zAGL <= maxHeight;
    if ~any(keep), error('No levels within 0-%d m AGL.', maxHeight); end
    if ~any(isfinite(theta(keep))) && ~any(isfinite(rh(keep))) && ...
            ~any(isfinite(wind(keep))) && ~any(isfinite(direction(keep)))
        error('All requested variables are missing below %d m AGL.', maxHeight);
    end
    data = table(zAGL(keep), theta(keep), rh(keep), wind(keep), ...
        p(keep), t(keep), direction(keep), 'VariableNames', {'HeightAGL_m', ...
        'PotentialTemperature_K', 'RelativeHumidity_pct', 'WindSpeed_ms', ...
        'Pressure_hPa', 'Temperature_C', 'WindDirection_deg'});
    data = sortrows(data, 'HeightAGL_m');
end

function x = getColumn(raw, names, name)
    idx = find(strcmp(names, name), 1);
    if isempty(idx), error('Required column %s is missing.', name); end
    x = raw(:, idx);
end
