using System;
using System.Collections.Generic;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Media;
using Microsoft.Win32;

namespace RelayHarbor.Standalone {
 public sealed partial class StandaloneUi {
    bool dark;
    readonly Dictionary<string,object> lightPalette=new Dictionary<string,object>();
    static readonly Dictionary<string,string> darkPalette=new Dictionary<string,string>{
        {"PageBrush","#0E192B"},{"SurfaceBrush","#18263A"},{"SoftBrush","#223348"},
        {"HighlightBrush","#203E67"},{"BorderBrushSoft","#30455E"},{"HeadingBrush","#EEF4FF"},
        {"BodyBrush","#CEE0F6"},{"HintBrush","#A8BDD7"},{"AccentInk","#92BFFF"},{"SeaBrush","#13283E"}
    };
    static bool WindowsDark(){
        try{
            return Convert.ToInt32(Registry.GetValue(
                @"HKEY_CURRENT_USER\Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
                "AppsUseLightTheme",1)??1)==0;
        }catch(Exception){return false;}
    }
    void InitTheme(){
        foreach(var key in darkPalette.Keys)lightPalette[key]=Win.Resources[key];
        var names=new[]{"ThemeSystem","ThemeLight","ThemeDark"};
        for(int i=0;i<names.Length;i++){
            int choice=i;
            var radio=Get<RadioButton>(names[i]);
            radio.IsChecked=speedPrefs.Theme==i;
            radio.Click+=(s,e)=>{speedPrefs.Theme=choice;ApplyTheme();SaveSpeedSettings();};
        }
        if(autoRefresh){
            Win.Loaded+=(s,e)=>SystemEvents.UserPreferenceChanged+=SystemThemeChanged;
            Win.Closed+=(s,e)=>SystemEvents.UserPreferenceChanged-=SystemThemeChanged;
        }
        ApplyTheme();
    }
    void SystemThemeChanged(object sender,UserPreferenceChangedEventArgs e){
        if(!closing)Win.Dispatcher.BeginInvoke(new Action(()=>{if(!closing&&speedPrefs.Theme==0)ApplyTheme();}));
    }
    void ApplyTheme(){
        bool next=speedPrefs.Theme==2||(speedPrefs.Theme==0&&autoRefresh&&WindowsDark());
        if(dark==next)return;
        dark=next;
        foreach(var item in darkPalette)
            Win.Resources[item.Key]=dark?new SolidColorBrush((Color)ColorConverter.ConvertFromString(item.Value)):lightPalette[item.Key];
        world.SetDark(dark);
        if(state!=null){UpdateNav();UpdateStatus();RenderProbes();RenderSpeed();RefreshAtlas();}
    }
 }
}
