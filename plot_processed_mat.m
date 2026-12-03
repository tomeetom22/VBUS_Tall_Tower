% Plot one column of a UTESpac output field over the most recent days.
% Edit these settings, then run this script in MATLAB.
folder = '/Users/tomw/Documents/VBUS/UTESpac-master/siteTallTowerConverted/output30';
filePattern = '*LPF_LinDet_*.mat';  % Change to '*.mat' or another qualifier as needed
field = 'CNR4_0p1Hz';                     % Field in the output struct
column = 15;                        % Data column (column 1 is time)
numDays = 7;                       % Calendar days ending with the latest file date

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

time = [];
values = [];
for i = 1:numel(files)
    data = load(fullfile(files(i).folder, files(i).name), 'output');
    assert(isfield(data, 'output') && isfield(data.output, field), ...
        'Field %s is missing from %s.', field, files(i).name);
    matrix = data.output.(field);
    assert(isnumeric(matrix) && ismatrix(matrix) && column >= 2 && ...
        column == floor(column) && column <= size(matrix, 2), ...
        'Choose a numeric data column (2 or higher) in %s.', field);
    time = [time; matrix(:, 1)]; %#ok<AGROW> MATLAB serial dates
    values = [values; matrix(:, column)]; %#ok<AGROW>
end

[time, order] = sort(time);
figure;
plot(datetime(time, 'ConvertFrom', 'datenum'), values(order));
xlabel('Time (UTC)');
ylabel(sprintf('%s, column %d', field, column), 'Interpreter', 'none');
title(sprintf('%s (last %d days)', field, numDays), 'Interpreter', 'none');
grid on;
