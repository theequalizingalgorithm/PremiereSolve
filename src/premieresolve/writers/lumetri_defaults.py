"""Neutral Lumetri input-LUT layout. Project IDs, embedded cubes and source paths excluded."""

SHADER = '''<Lumetri>
  <guid>"$GUID"</guid>
  <version>"3"</version>
  <name>""</name>
  <keyframe>
    <time>"0"</time>
    <tween>"0"</tween>
    <easein>"1"</easein>
    <easeout>"1"</easeout>
    <selectedlayer>"0"</selectedlayer>
    <shader>
      <name>"__GroupBegin"</name>
      <customname>"__GroupBegin"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <__PrColor>"1"</__PrColor>
        <__CustomOn>"1"</__CustomOn>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupBegin"</name>
      <customname>"__GroupBegin"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
      </parameters>
    </shader>
    <shader>
      <name>"LUT"</name>
      <customname>"LUT"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <__Embed>"1"</__Embed>
        <LUT>"$LUT"</LUT>
      </parameters>
    </shader>
    <shader>
      <name>"Linearize"</name>
      <customname>"Gamma 2.4 to Linear"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Gamma>"2.4"</Gamma>
      </parameters>
    </shader>
    <shader>
      <name>"BasicCorrection3"</name>
      <customname>"Basic Correction"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Exposure>"D0"</Exposure>
        <Blacks>"D0"</Blacks>
        <DiffWhite>"N100"</DiffWhite>
        <Contrast>"D0"</Contrast>
        <Shadows>"D0"</Shadows>
        <Temp>"D0"</Temp>
        <Whites>"D0"</Whites>
        <Specular>"D0"</Specular>
        <Highlights>"D0"</Highlights>
        <Saturation>"D100"</Saturation>
        <Tint>"D0"</Tint>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupEnd"</name>
      <customname>"Basic Correction"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Collapsed>"1"</Collapsed>
        <__Basic>"1"</__Basic>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupBegin"</name>
      <customname>"__GroupBegin"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupBegin"</name>
      <customname>"__GroupBegin"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <__Embed>"1"</__Embed>
        <__Preset>"*"</__Preset>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupEnd"</name>
      <customname>"Preset"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <__Intensity>"100"</__Intensity>
      </parameters>
    </shader>
    <shader>
      <name>"LookAdjustments"</name>
      <customname>"Look Adjustments"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <LoHiSplit>"D0"</LoHiSplit>
        <ShadowTint.Z>"D1"</ShadowTint.Z>
        <HighlightTint.Z>"D1"</HighlightTint.Z>
        <Vibrance>"D0"</Vibrance>
        <Fade>"D0"</Fade>
        <ShadowTint.Y>"D1"</ShadowTint.Y>
        <HighlightTint.X>"D1"</HighlightTint.X>
        <HighlightTint.Y>"D1"</HighlightTint.Y>
        <Saturation>"D100"</Saturation>
        <ShadowTint.X>"D1"</ShadowTint.X>
      </parameters>
    </shader>
    <shader>
      <name>"Sharpness"</name>
      <customname>"Sharpness"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Sharpness>"D0"</Sharpness>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupEnd"</name>
      <customname>"Look"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <__Look>"1"</__Look>
        <Collapsed>"1"</Collapsed>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupBegin"</name>
      <customname>"__GroupBegin"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
      </parameters>
    </shader>
    <shader>
      <name>"ToneCurves"</name>
      <customname>"Tone+RGB Curves"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <ToneCurvesLuma>"cubic,value:0@0;1@1"</ToneCurvesLuma>
        <ToneCurvesBlue>"cubic,value:0@0;1@1"</ToneCurvesBlue>
        <ToneCurvesGreen>"cubic,value:0@0;1@1"</ToneCurvesGreen>
        <Range>"100"</Range>
        <ToneCurvesRed>"cubic,value:0@0;1@1"</ToneCurvesRed>
      </parameters>
    </shader>
    <shader>
      <name>"ColorCurves"</name>
      <customname>"Hue/Hue Hue/Lum Hue/Sat Lum/Sat Curves"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <HueHueEnabled>"1"</HueHueEnabled>
        <HueHueCurve>"non-over-const,value:1@0;1@1"</HueHueCurve>
        <SatSatEnabled>"1"</SatSatEnabled>
        <HueSatEnabled>"1"</HueSatEnabled>
        <LumSatEnabled>"1"</LumSatEnabled>
        <SatSatCurve>"non-over-const,value:0@0;0@1"</SatSatCurve>
        <HueLumEnabled>"1"</HueLumEnabled>
        <HueLumCurve>"non-over-const,value:1@0;1@1"</HueLumCurve>
        <LumSatCurve>"non-over-const,value:0@0;0@1"</LumSatCurve>
        <HueSatCurve>"non-over-const,value:1@0;1@1"</HueSatCurve>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupEnd"</name>
      <customname>"Curves"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Collapsed>"1"</Collapsed>
        <__Curves>"1"</__Curves>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupBegin"</name>
      <customname>"__GroupBegin"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
      </parameters>
    </shader>
    <shader>
      <name>"Wheels"</name>
      <customname>"Wheels"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <DiffWhite>"N100"</DiffWhite>
        <Midtones.Z>"D0"</Midtones.Z>
        <Shadows.Y>"D0"</Shadows.Y>
        <Specular.Z>"D0"</Specular.Z>
        <Shadows.X>"D0"</Shadows.X>
        <Highlights.Z>"D0"</Highlights.Z>
        <Highlights.X>"D0"</Highlights.X>
        <Shadows.Z>"D0"</Shadows.Z>
        <Specular.Y>"D0"</Specular.Y>
        <Midtones.Y>"D0"</Midtones.Y>
        <Midtones.X>"D0"</Midtones.X>
        <Specular.X>"D0"</Specular.X>
        <Highlights.Y>"D0"</Highlights.Y>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupEnd"</name>
      <customname>"Wheels"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Collapsed>"1"</Collapsed>
        <__Wheels>"1"</__Wheels>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupBegin"</name>
      <customname>"__GroupBegin"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
      </parameters>
    </shader>
    <shader>
      <name>"SecondaryLayer"</name>
      <customname>"SecondaryLayer"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <enableHLS.Y>"N1"</enableHLS.Y>
        <Midtones.Z>"D0"</Midtones.Z>
        <Shadows.Y>"D0"</Shadows.Y>
        <Specular.Z>"D0"</Specular.Z>
        <toleranceHLS.Z>"N0"</toleranceHLS.Z>
        <rangeHLS.X>"N0"</rangeHLS.X>
        <Denoise>"D0"</Denoise>
        <rangeHLS.Y>"N0"</rangeHLS.Y>
        <middleHLS.Z>"N0.5"</middleHLS.Z>
        <Shadows.X>"D0"</Shadows.X>
        <Sharpness>"D0"</Sharpness>
        <enableHLS.X>"N1"</enableHLS.X>
        <Highlights.Z>"D0"</Highlights.Z>
        <invert.X>"D0"</invert.X>
        <Highlights.X>"D0"</Highlights.X>
        <enableHLS.Z>"N1"</enableHLS.Z>
        <Contrast>"D0"</Contrast>
        <middleHLS.X>"N180"</middleHLS.X>
        <toleranceHLS.Y>"N0"</toleranceHLS.Y>
        <Shadows.Z>"D0"</Shadows.Z>
        <Specular.Y>"D0"</Specular.Y>
        <Midtones.Y>"D0"</Midtones.Y>
        <Temp>"D0"</Temp>
        <toleranceHLS.X>"N0"</toleranceHLS.X>
        <Midtones.X>"D0"</Midtones.X>
        <Specular.X>"D0"</Specular.X>
        <Blur>"D0"</Blur>
        <middleHLS.Y>"N0.5"</middleHLS.Y>
        <rangeHLS.Z>"N0"</rangeHLS.Z>
        <Saturation>"D100"</Saturation>
        <Highlights.Y>"D0"</Highlights.Y>
        <Tint>"D0"</Tint>
        <ShowKey>"D0"</ShowKey>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupEnd"</name>
      <customname>"Secondaries"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <__Secondaries>"1"</__Secondaries>
        <Collapsed>"1"</Collapsed>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupBegin"</name>
      <customname>"__GroupBegin"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
      </parameters>
    </shader>
    <shader>
      <name>"Vignette"</name>
      <customname>"Vignette"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"2"</vectormask>
      <linked>"0"</linked>
      <shadermask>
        <name>""</name>
        <midpoint>"50"</midpoint>
        <roundness>"0"</roundness>
        <feather>"50"</feather>
      </shadermask>
      <parameters>
        <__Feather>"50"</__Feather>
        <__Roundness>"D0"</__Roundness>
        <Vignette>"D0"</Vignette>
        <__Midpoint>"50"</__Midpoint>
      </parameters>
    </shader>
    <shader>
      <name>"HighlightRecovery"</name>
      <customname>"HighlightRecovery"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Gamma>"2.4"</Gamma>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupEnd"</name>
      <customname>"Effects"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Collapsed>"1"</Collapsed>
        <__Effects>"1"</__Effects>
      </parameters>
    </shader>
    <shader>
      <name>"__GroupEnd"</name>
      <customname>"Premiere Color"</customname>
      <visible>"1"</visible>
      <lockedvisible>"0"</lockedvisible>
      <opacity>"1"</opacity>
      <mask>"0"</mask>
      <vectormask>"0"</vectormask>
      <linked>"0"</linked>
      <parameters>
        <Collapsed>"1"</Collapsed>
      </parameters>
    </shader>
  </keyframe>
  <properties>
  </properties>
</Lumetri>
'''

PARAMETERS = (
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>1</ParameterID><Name>Blob</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64" /></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>62</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>2</ParameterID><ParameterControlType>11</ParameterControlType><Name>Basic Correction</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>3</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>4</ParameterID><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64" /></ArbVideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>95</ParameterID><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">/v4=</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="6e02e8bb-2569-46b2-8ab1-4ab11c43e9c8" Version="10"><DiscontinuousInterpolate>true</DiscontinuousInterpolate><ParameterID>5</ParameterID><Name>Input LUT</Name><StartKeyframe>0,0,0,0,0,0,0,0</StartKeyframe><UpperBound>11</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="6e02e8bb-2569-46b2-8ab1-4ab11c43e9c8" Version="10"><DiscontinuousInterpolate>true</DiscontinuousInterpolate><ParameterID>127</ParameterID><ParameterControlType>10</ParameterControlType><Name>Input LUT</Name><StartKeyframe>-91445760000000000,0,0,0,0,0,0,0</StartKeyframe><UpperBound>11</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>63</ParameterID><Name>HDR White</Name><StartKeyframe>-91445760000000000,100.,0,0,0,0,0,0</StartKeyframe><UpperBound>1000</UpperBound><LowerBound>100</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>120</ParameterID><ParameterControlType>16</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>119</ParameterID><ParameterControlType>16</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>123</ParameterID><Name>Intensity</Name><StartKeyframe>-91445760000000000,50.,0,0,0,0,0,0</StartKeyframe><UpperBound>100</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>6</ParameterID><ParameterControlType>11</ParameterControlType><Name>Color</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>94</ParameterID><Name>White Balance</Name><StartKeyframe>-91445760000000000,18374897589125431296,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>7</ParameterID><UpperUIBound>100</UpperUIBound><Name>Temperature</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>300</UpperBound><LowerBound>-300</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>8</ParameterID><UpperUIBound>100</UpperUIBound><Name>Tint</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>300</UpperBound><LowerBound>-300</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>20</ParameterID><UpperUIBound>200</UpperUIBound><Name>Saturation</Name><StartKeyframe>-91445760000000000,100.,0,0,0,0,0,0</StartKeyframe><UpperBound>300</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>9</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>10</ParameterID><ParameterControlType>11</ParameterControlType><Name>Light</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>11</ParameterID><UpperUIBound>5</UpperUIBound><Name>Exposure</Name><LowerUIBound>-5</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>7</UpperBound><LowerBound>-7</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>12</ParameterID><UpperUIBound>100</UpperUIBound><Name>Contrast</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>-150</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>13</ParameterID><UpperUIBound>100</UpperUIBound><Name>Highlights</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>-150</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>14</ParameterID><UpperUIBound>100</UpperUIBound><Name>Shadows</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>-150</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>15</ParameterID><UpperUIBound>100</UpperUIBound><Name>Whites</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>-150</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>16</ParameterID><UpperUIBound>100</UpperUIBound><Name>Blacks</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>-150</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>64</ParameterID><UpperUIBound>100</UpperUIBound><Name>HDR Specular</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>-150</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>17</ParameterID><ParameterControlType>16</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>18</ParameterID><ParameterControlType>16</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>19</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>21</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>22</ParameterID><ParameterControlType>11</ParameterControlType><Name>Creative</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>23</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>24</ParameterID><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">/v4=</StartKeyframeValue></ArbVideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>96</ParameterID><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">/v4=</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="6e02e8bb-2569-46b2-8ab1-4ab11c43e9c8" Version="10"><DiscontinuousInterpolate>true</DiscontinuousInterpolate><ParameterID>25</ParameterID><Name>Look</Name><StartKeyframe>0,0,0,0,0,0,0,0</StartKeyframe><UpperBound>68</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="6e02e8bb-2569-46b2-8ab1-4ab11c43e9c8" Version="10"><DiscontinuousInterpolate>true</DiscontinuousInterpolate><ParameterID>128</ParameterID><ParameterControlType>10</ParameterControlType><Name>Look</Name><StartKeyframe>-91445760000000000,0,0,0,0,0,0,0</StartKeyframe><UpperBound>68</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>129</ParameterID><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64" /></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="6e02e8bb-2569-46b2-8ab1-4ab11c43e9c8" Version="10"><DiscontinuousInterpolate>true</DiscontinuousInterpolate><ParameterID>130</ParameterID><Name>Color Space</Name><StartKeyframe>-91445760000000000,26,0,0,0,0,0,0</StartKeyframe><UpperBound>32</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>26</ParameterID><Name>Intensity</Name><StartKeyframe>-91445760000000000,100.,0,0,0,0,0,0</StartKeyframe><UpperBound>200</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>27</ParameterID><ParameterControlType>11</ParameterControlType><Name>Adjustments</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>28</ParameterID><UpperUIBound>100</UpperUIBound><Name>Faded Film</Name><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>29</ParameterID><Name>Sharpen</Name><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>100</UpperBound><LowerBound>-100</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>30</ParameterID><Name>Vibrance</Name><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>100</UpperBound><LowerBound>-100</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>31</ParameterID><UpperUIBound>200</UpperUIBound><Name>Saturation</Name><StartKeyframe>-91445760000000000,100.,0,0,0,0,0,0</StartKeyframe><UpperBound>300</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>32</ParameterID><ParameterControlType>9</ParameterControlType><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>33</ParameterID><UpperUIBound>100</UpperUIBound><Name>Tint Balance</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>-150</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>34</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>35</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>36</ParameterID><ParameterControlType>11</ParameterControlType><Name>Curves</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>37</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>38</ParameterID><ParameterControlType>11</ParameterControlType><Name>RGB Curves</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>118</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>65</ParameterID><Name>HDR Range</Name><StartKeyframe>-91445760000000000,100.,0,0,0,0,0,0</StartKeyframe><UpperBound>10000</UpperBound><LowerBound>100</LowerBound></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>39</ParameterID><ParameterControlType>9</ParameterControlType><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AAAAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8D8AAAAAAADwPwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAACAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAPA/AAAAAAAA8D8AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAADwPwAAAAAAAPA/AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAIAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8D8AAAAAAADwPwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>40</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>41</ParameterID><ParameterControlType>11</ParameterControlType><Name>Hue Saturation Curves</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>104</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>113</ParameterID><Name>Hue (vs Sat) Selector</Name><StartKeyframe>-91445760000000000,18374686479671623936,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>42</ParameterID><ParameterControlType>9</ParameterControlType><Name>Hue vs Sat</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8D8AAAAAAADwPwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>105</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>114</ParameterID><Name>Hue (vs Hue) Selector</Name><StartKeyframe>-91445760000000000,18374686479671623936,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>106</ParameterID><ParameterControlType>9</ParameterControlType><Name>Hue vs Hue</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8D8AAAAAAADwPwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>107</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>115</ParameterID><Name>Hue (vs Luma) Selector</Name><StartKeyframe>-91445760000000000,18374686479671623936,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>108</ParameterID><ParameterControlType>9</ParameterControlType><Name>Hue vs Luma</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8D8AAAAAAADwPwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>109</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>116</ParameterID><Name>Luma (vs Sat) Selector</Name><StartKeyframe>-91445760000000000,18374686479671623936,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>110</ParameterID><ParameterControlType>9</ParameterControlType><Name>Luma vs Sat</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8D8AAAAAAADwPwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>111</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>117</ParameterID><Name>Sat (vs Sat) Selector</Name><StartKeyframe>-91445760000000000,18374686479671623936,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>112</ParameterID><ParameterControlType>9</ParameterControlType><Name>Sat vs Sat</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA8D8AAAAAAADwPwAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>43</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>44</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>45</ParameterID><ParameterControlType>11</ParameterControlType><Name>Color Wheels &amp; Match</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>46</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>101</ParameterID><ParameterControlType>16</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>102</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>103</ParameterID><ParameterControlType>16</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>66</ParameterID><Name>HDR White</Name><StartKeyframe>-91445760000000000,100.,0,0,0,0,0,0</StartKeyframe><UpperBound>1000</UpperBound><LowerBound>100</LowerBound></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>47</ParameterID><ParameterControlType>9</ParameterControlType><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAA</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>48</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>67</ParameterID><ParameterControlType>11</ParameterControlType><Name>HSL Secondary</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>68</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>69</ParameterID><ParameterControlType>11</ParameterControlType><Name>Key</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>70</ParameterID><Name>Set color</Name><StartKeyframe>-91445760000000000,18374686479671623680,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>71</ParameterID><Name>Add color</Name><StartKeyframe>-91445760000000000,18374686479671623680,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="0fde4e9f-f895-4ba3-b0fe-9a6feafda583" Version="10"><ParameterID>72</ParameterID><Name>Remove color</Name><StartKeyframe>-91445760000000000,18374686479671623680,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>73</ParameterID><ParameterControlType>9</ParameterControlType><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AAAAAD8AAAAAAAAAAAEAAAA/AAAAAAAAAAABAAAAPwAAAAAAAAAAAQ==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>74</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="6e02e8bb-2569-46b2-8ab1-4ab11c43e9c8" Version="10"><DiscontinuousInterpolate>true</DiscontinuousInterpolate><ParameterID>75</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,0,0,0,0,0,0,0</StartKeyframe><UpperBound>2</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>76</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>77</ParameterID><ParameterControlType>16</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>78</ParameterID><ParameterControlType>16</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>79</ParameterID><ParameterControlType>12</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>80</ParameterID><ParameterControlType>11</ParameterControlType><Name>Refine</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>81</ParameterID><Name>Denoise</Name><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>100</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>82</ParameterID><UpperUIBound>30</UpperUIBound><Name>Blur</Name><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>1000</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>83</ParameterID><ParameterControlType>12</ParameterControlType><Name>Blur</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>84</ParameterID><ParameterControlType>11</ParameterControlType><Name>Correction</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><Node Version="1"><Properties Version="1"><ECP.Custom.Expanded>true</ECP.Custom.Expanded></Properties></Node><ParameterID>85</ParameterID><ParameterControlType>9</ParameterControlType><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAAAAAAAAAAAAAAAAAAAADgPwAAAAAAAAAA</StartKeyframeValue></ArbVideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>93</ParameterID><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AAAAAA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>86</ParameterID><UpperUIBound>100</UpperUIBound><Name>Temperature</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>300</UpperBound><LowerBound>-300</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>87</ParameterID><UpperUIBound>100</UpperUIBound><Name>Tint</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>300</UpperBound><LowerBound>-300</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>88</ParameterID><UpperUIBound>100</UpperUIBound><Name>Contrast</Name><LowerUIBound>-100</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>150</UpperBound><LowerBound>-150</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>89</ParameterID><Name>Sharpen</Name><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>100</UpperBound><LowerBound>-100</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>90</ParameterID><UpperUIBound>200</UpperUIBound><Name>Saturation</Name><StartKeyframe>-91445760000000000,100.,0,0,0,0,0,0</StartKeyframe><UpperBound>300</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>91</ParameterID><ParameterControlType>12</ParameterControlType><Name>Saturation</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>92</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>49</ParameterID><ParameterControlType>11</ParameterControlType><Name>Vignette</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>50</ParameterID><Name> </Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>51</ParameterID><UpperUIBound>3</UpperUIBound><Name>Amount</Name><LowerUIBound>-3</LowerUIBound><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>5</UpperBound><LowerBound>-5</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>52</ParameterID><Name>Midpoint</Name><StartKeyframe>-91445760000000000,50.,0,0,0,0,0,0</StartKeyframe><UpperBound>100</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>53</ParameterID><Name>Roundness</Name><StartKeyframe>-91445760000000000,0.,0,0,0,0,0,0</StartKeyframe><UpperBound>100</UpperBound><LowerBound>-100</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>54</ParameterID><Name>Feather</Name><StartKeyframe>-91445760000000000,50.,0,0,0,0,0,0</StartKeyframe><UpperBound>100</UpperBound><LowerBound>0</LowerBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>55</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>56</ParameterID><ParameterControlType>11</ParameterControlType><Name>SpeedGrade Custom</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>57</ParameterID><Name>Custom Layer</Name><StartKeyframe>-91445760000000000,true,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>58</ParameterID><ParameterControlType>16</ParameterControlType><Name>unused</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>59</ParameterID><ParameterControlType>16</ParameterControlType><Name>unused</Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>60</ParameterID><Name> </Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">/v4=</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>61</ParameterID><ParameterControlType>12</ParameterControlType><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe><UpperBound>false</UpperBound></VideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>97</ParameterID><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>98</ParameterID><Name>Embedded LUTs</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64" /></ArbVideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>99</ParameterID><Name>Media Embedded LUT type</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">AAAAAA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>100</ParameterID><Name>Media Embedded Lut blob</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">/v4=</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="a4ff2d6e-7ac2-44f8-9d52-17d9ca50e542" Version="10"><ParameterID>121</ParameterID><ParameterControlType>10</ParameterControlType><Name>SemanticAutoTone Progress</Name><LowerUIBound>0</LowerUIBound><StartKeyframe>-91445760000000000,-1.,0,0,0,0,0,0</StartKeyframe><UpperBound>1</UpperBound><LowerBound>-1</LowerBound></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>122</ParameterID><Name>Auto Tone Analytics Data</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">ewAiAG0AQQB1AHQAbwBUAG8AbgBlAFAAcgBlAHMAcwBlAGQAIgA6AGYAYQBsAHMAZQAsACIAbQBCAGwAYQBjAGsAcwAiADoAMAAsACIAbQBDAG8AbgB0AHIAYQBzAHQAIgA6ADAALAAiAG0ARQB4AHAAbwBzAHUAcgBlACIAOgAwACwAIgBtAEgAaQBnAGgAbABpAGcAaAB0AHMAIgA6ADAALAAiAG0ATABhAHMAdABQAHIAZQBzAHMAZQBkAEEAdQB0AG8AVABvAG4AZQBCAHUAdAB0AG8AbgAiADoAMAAsACIAbQBSAGUAcwBlAHQAUAByAGUAcwBzAGUAZAAiADoAZgBhAGwAcwBlACwAIgBtAFMAYQB0AHUAcgBhAHQAaQBvAG4AIgA6ADAALAAiAG0AUwBoAGEAZABvAHcAcwAiADoAMAAsACIAbQBUAGUAbQBwAGUAcgBhAHQAdQByAGUAIgA6ADAALAAiAG0AVABpAG4AdAAiADoAMAAsACIAbQBXAGgAaQB0AGUAcwAiADoAMAB9AA==</StartKeyframeValue></ArbVideoComponentParam>',
    '<VideoComponentParam ClassID="cc12343e-f113-4d3b-ae05-b287db77d461" Version="10"><ParameterID>124</ParameterID><ParameterControlType>10</ParameterControlType><Name> </Name><StartKeyframe>-91445760000000000,false,0,0,0,0,0,0</StartKeyframe></VideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>125</ParameterID><Name>LUTAsset</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">/v4=</StartKeyframeValue></ArbVideoComponentParam>',
    '<ArbVideoComponentParam ClassID="313e54d4-6903-49ad-b0bf-8262cdd10f4e" Version="3"><ParameterID>126</ParameterID><Name>LookAsset</Name><StartKeyframePosition>-91445760000000000</StartKeyframePosition><StartKeyframeValue Encoding="base64">/v4=</StartKeyframeValue></ArbVideoComponentParam>',
)
