package org.kiwix.workbench.qa012.test;

/** Both reads are pre-contact. Source must verify the original AM/WM session on each read. */
final class PickerContact {
  static final class Pin<T> {
    final int window,action; final T row; final Object bounds,container,list;
    Pin(int w,int a,T r,Object b,Object c,Object l){window=w;action=a;row=r;bounds=b;container=c;list=l;}
    void verifyTarget(Pin<T> other){
      if(other==null)throw new IllegalStateException("picker target missing");
      if(window!=other.window)throw new IllegalStateException("picker window changed");
      if(!container.equals(other.container)||!list.equals(other.list))throw new IllegalStateException("picker listing changed");
      if(!row.equals(other.row))throw new IllegalStateException("picker row changed");
      if(action!=other.action)throw new IllegalStateException("picker action changed");
    }
    void verify(Pin<T> other){
      verifyTarget(other);
      if(!bounds.equals(other.bounds))throw new IllegalStateException("picker bounds changed");
    }
  }
  // A quiet accessibility event stream does not mean the drawer has stopped
  // moving. Pin the target on first sight; only its bounds may settle before acquisition.
  interface Landing<T>{ void settle(); Pin<T> read(); boolean inTime(); }
  static <T> Pin<T> first(Landing<T> source,String absent){
    Pin<T> previous=null;
    while(source.inTime()){
      source.settle();
      if(!source.inTime())break;
      Pin<T> current=source.read();
      if(!source.inTime())break;
      if(previous!=null){
        previous.verifyTarget(current);
        if(previous.bounds.equals(current.bounds))return current;
      }
      previous=current;
    }
    throw new IllegalStateException(absent);
  }
  interface Source<T>{ Pin<T> read(); boolean fresh(); boolean inTime(); }
  static <T> T acquire(Pin<T> original,Source<T> source){
    Pin<T> live=null;
    for(int i=0;i<2;i++){
      if(!source.inTime())throw new IllegalStateException("stage timeout");
      live=source.read();original.verify(live);
      if(!source.inTime())throw new IllegalStateException("stage timeout");
      if(!source.fresh())throw new IllegalStateException("picker proof expired");
    }
    return live.row;
  }
}
