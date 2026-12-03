% Starter: load 30-minute IRGASON H2O and the 18 m SHT45 RH/temperature.
% RH is converted to specific humidity using the IRGASON pressure.
matFolder = '/Users/tomw/Documents/VBUS/UTESpac-master/siteTallTowerConverted/output30';
lemsFolder = '/Users/tomw/Documents/VBUS/LEMSv3/Data/FleetBlock_Data/TallTower/LEMSTT';
filePattern = '*LPF_LinDet_*.mat';
numDays = 7;                 % Calendar days ending on endDate
endDate = [];                % [] = latest MAT file; or datetime(2026,11,12)
fastField = 'Fast_20Hz';
h2oHeader = 'H2O_17.5';     % 17.5 m IRGASON H2O density (g/m^3)
pressureHeader = 'IRGA_AirPressure'; % IRGASON air pressure (kPa)
rhHeader = 'SHT3_Hum_Pct';   % 18 m SHT45 relative humidity (%)
tempHeader = 'SHT3_Amb_C';   % 18 m SHT45 air temperature (deg C)

files = dir(fullfile(matFolder, filePattern));
dates = NaT(size(files));
for i = 1:numel(files)
    dateText = regexp(files(i).name, '\d{4}_\d{2}_\d{2}(?=\.mat$)', 'match', 'once');
    if ~isempty(dateText)
        dates(i) = datetime(dateText, 'InputFormat', 'yyyy_MM_dd');
    end
end
assert(any(~isnat(dates)), 'No dated MAT files found in %s.', matFolder);
assert(isscalar(numDays) && numDays >= 1 && numDays == floor(numDays), ...
    'numDays must be a positive integer.');
if isempty(endDate)
    endDate = max(dates(~isnat(dates)));
end
endDate = dateshift(endDate, 'start', 'day');
startDate = endDate - days(numDays - 1);
[dates, order] = sort(dates);
files = files(order);
files = files(~isnat(dates) & dates >= startDate & dates <= endDate);
assert(~isempty(files), 'No MAT files found in the selected date range.');

fastTime = datetime.empty(0, 1);
h2oDensity = [];
pressureKPa = [];
for i = 1:numel(files)
    data = load(fullfile(files(i).folder, files(i).name), 'output');
    assert(isfield(data, 'output') && isfield(data.output, fastField) && ...
        isfield(data.output, [fastField 'Header']), 'Fast data or header missing in %s.', files(i).name);
    header = data.output.([fastField 'Header']);
    h2oColumn = find(strcmp(header(1, :), h2oHeader));
    pressureColumn = find(strcmp(header(1, :), pressureHeader));
    assert(isscalar(h2oColumn), 'Could not find unique %s in %s.', h2oHeader, files(i).name);
    assert(isscalar(pressureColumn), 'Could not find unique %s in %s.', pressureHeader, files(i).name);
    fast = data.output.(fastField);
    fastTime = [fastTime; datetime(fast(:, 1), 'ConvertFrom', 'datenum')]; %#ok<AGROW>
    h2oDensity = [h2oDensity; fast(:, h2oColumn)]; %#ok<AGROW>
    pressureKPa = [pressureKPa; fast(:, pressureColumn)]; %#ok<AGROW>
end
[fastTime, order] = sort(fastTime);
h2oDensity = h2oDensity(order);
pressureKPa = pressureKPa(order);

rhTime = datetime.empty(0, 1);
relativeHumidity = [];
airTemperature = [];
rhFiles = dir(fullfile(lemsFolder, 'LEMSTT*.CSV'));
for i = 1:numel(rhFiles)
    path = fullfile(rhFiles(i).folder, rhFiles(i).name);
    opts = detectImportOptions(path, 'VariableNamingRule', 'preserve');
    needed = {'#timestamp', rhHeader, tempHeader};
    if ~all(ismember(needed, opts.VariableNames))
        fprintf('Skipping %s: missing SHT3 columns.\n', rhFiles(i).name);
        continue
    end
    opts.SelectedVariableNames = needed;
    opts = setvartype(opts, '#timestamp', 'string');
    tableData = readtable(path, opts);
    t = datetime(tableData.('#timestamp'), 'InputFormat', 'yyyy-MM-dd HH:mm:ss');
    keep = t >= startDate & t < endDate + days(1);
    rhTime = [rhTime; t(keep)]; %#ok<AGROW>
    relativeHumidity = [relativeHumidity; tableData.(rhHeader)(keep)]; %#ok<AGROW>
    airTemperature = [airTemperature; tableData.(tempHeader)(keep)]; %#ok<AGROW>
end
[rhTime, order] = sort(rhTime);
relativeHumidity = relativeHumidity(order);
airTemperature = airTemperature(order);
if isempty(rhTime)
    warning('No 18 m RH records found in the selected date range.');
end

% Half-hour bins are [start, end), labeled by their UTC end time.
slowTime = (startDate + minutes(30):minutes(30):endDate + days(1))';
slowRH = nan(size(slowTime));
slowTemperature = nan(size(slowTime));
slowDensity = RHtoRhoV(relativeHumidity, airTemperature + 273.15);
lems_rhov = nan(size(slowTime));
pressureAtRH = nan(size(slowTime));
for i = 1:numel(slowTime)
    inInterval = rhTime >= slowTime(i) - minutes(30) & rhTime < slowTime(i);
    slowRH(i) = mean(relativeHumidity(inInterval), 'omitnan');
    slowTemperature(i) = mean(airTemperature(inInterval), 'omitnan');
    lems_rhov(i) = mean(slowDensity(inInterval), 'omitnan');
    % Allow the UTESpac end timestamp to differ from the boundary by up to
    % one minute (e.g. its last 20 Hz sample may be just before the boundary).
    matchingPressure = abs(fastTime - slowTime(i)) <= minutes(1);
    if nnz(matchingPressure) > 1
        warning('Multiple pressure records near %s; using their mean.', string(slowTime(i)));
    end
    pressureAtRH(i) = mean(pressureKPa(matchingPressure), 'omitnan');
end
pressureAtRH(pressureAtRH <= 0) = NaN;
% lems_rhov is the 30-minute mean of the 0.1 Hz vapor density (g/m^3).

%% Plot both separate

figure;
tiledlayout(2, 1);
nexttile;
plot(fastTime, h2oDensity);
ylabel('IRGASON H_2O density (g/m^3)');
title('17.5 m IRGASON: 30-minute mean');
grid on;
nexttile;
plot(slowTime, lems_rhov);
ylabel('SHT H_2O Density (g/m^3)');
xlabel('Time');
title('17.5 m SHT45: 30-minute mean');
grid on;

%% One to one plot

% Match interval end times rather than pairing rows by position.
irgaMatched = nan(size(slowTime));
for i = 1:numel(slowTime)
    matches = find(abs(fastTime - slowTime(i)) <= minutes(1));
    if numel(matches) == 1
        irgaMatched(i) = h2oDensity(matches);
    elseif numel(matches) > 1
        warning('Multiple IRGASON records near %s; skipping this interval.', string(slowTime(i)));
    end
end
valid = isfinite(irgaMatched) & isfinite(lems_rhov);
x = irgaMatched(valid);
y = lems_rhov(valid);
assert(numel(x) >= 2 && numel(unique(x)) >= 2, ...
    'The fit needs at least two matched observations with different IRGASON values.');
model = fitlm(x, y); % SHT density = intercept + slope * IRGASON density
limits = [min([x; y]), max([x; y])];

figure;
hold on;
plot(x, y, '.', 'DisplayName', 'Observations');
plot(limits, limits, '--', 'DisplayName', '1:1');
fitX = [min(x); max(x)];
plot(fitX, predict(model, fitX), 'r-', 'DisplayName', 'Linear fit');
text(0.05, 0.95, sprintf('Slope = %.3f\nIntercept = %.3f g/m^3\nR^2 = %.3f\nn = %d', ...
    model.Coefficients.Estimate(2), model.Coefficients.Estimate(1), ...
    model.Rsquared.Ordinary, numel(x)), ...
    'Units', 'normalized', 'VerticalAlignment', 'top', 'BackgroundColor', 'white');
xlabel('IRGASON H_2O density (g/m^3)')
ylabel('SHT H_2O density (g/m^3)')
legend('Location', 'best');
grid on;
hold off;
