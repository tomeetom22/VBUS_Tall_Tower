function rhov = RHtoRhoV(RH,T)
% Adapted from RHtoSpecHum.m (by Eric Pardyjak)
% rhov [g/m^3], RH [%], T [K]

% constants
l_v = 2.5e6;    %Latent Heat of Vaporization (J/kg)
R_v = 461.5;    %Gas Constant for water (J-K/kg)
T_0 = 273.15;   %Reference Temperature
es0 = 6.11;     %Reference Vapor Pressure at 273.15 (hPa)

%Find Saturated Vapor Pressure
es = es0.*exp((l_v/R_v).*(1/T_0-1./(T)));
e = RH./100.*es; % vapor pressure

rhov = (e .* 100) ./ (R_v .* T); % kg/m^3 % Wallace & Hobbs pg 66
rhov = rhov.*1000; %g/m^3
end