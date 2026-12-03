% Plot a field from UTESpac raw conditioned data. Edit settings and run.
folder = '/Users/tomw/Documents/VBUS/UTESpac-master/siteTallTowerConverted/outputRAW';
filePattern = '*LPF_LinDet_*.mat';
field = 'rhov';              % Field in rawFlux, e.g. rhov, u, w, or sonTs
column = 1;                  % Sensor column within the selected field
numDays = 2;                 % Calendar days ending with the latest file date

files = dir(fullfile(folder, filePattern));
dates = NaT(size(files));
for i = 1:numel(files)
    dateText = regexp(files(i).name, '\d{4}_\d{2}_\d{2}(?=\.mat$)', 'match', 'once');
    if ~isempty(dateText)
        dates(i) = datetime(dateText, 'InputFormat', 'yyyy_MM_dd');
    end
end
assert(any(~isnat(dates)), 'No dated MAT files found in %s.', folder);
assert(isscalar(numDays) && numDays >= 1 && numDays == floor(numDays), ...
    'numDays must be a positive integer.');
[dates, order] = sort(dates);
files = files(order);
latest = max(dates(~isnat(dates)));
files = files(~isnat(dates) & dates >= latest - days(numDays - 1));

figure;
hold on;
for i = 1:numel(files)
    fprintf('Loading %s\n', files(i).name);
    data = load(fullfile(files(i).folder, files(i).name), 'rawFlux');
    assert(isfield(data, 'rawFlux') && isfield(data.rawFlux, 't') && ...
        isfield(data.rawFlux, field), 'Field %s or time is missing from %s.', ...
        field, files(i).name);
    matrix = data.rawFlux.(field);
    time = data.rawFlux.t(:);
    assert(isnumeric(matrix) && ismatrix(matrix) && size(matrix, 1) == numel(time) && ...
        isscalar(column) && column >= 1 && column == floor(column) && ...
        column <= size(matrix, 2), 'Invalid data or column for %s in %s.', field, files(i).name);
    plot(datetime(time, 'ConvertFrom', 'datenum'), matrix(:, column));
    clear data matrix time
end
hold off;
xlabel('Time');
ylabel(sprintf('%s, column %d', field, column), 'Interpreter', 'none');
title(sprintf('%s (last %d days)', field, numDays), 'Interpreter', 'none');
grid on;
